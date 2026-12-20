import argparse
import asyncio
import json
import os
import re
import secrets
import signal
import threading
import time
from contextlib import nullcontext
from pathlib import Path

from aiohttp import web, WSMsgType

from .encoder import Encoder, config
from .source import Latest, camera, jpeg, synthetic

HOST = "127.0.0.1"
ROOT = Path(__file__).parent
now = time.monotonic


class Trace:
    def __init__(self, path):
        self.run = secrets.token_hex(8)
        self.lock = threading.Lock()
        self.file = path.open("x")

    def __call__(self, kind, **data):
        with self.lock:
            print(json.dumps(dict(run=self.run, t=now(), wall=time.time(),
                                  kind=kind, **data)), file=self.file, flush=True)


async def read(ws, timeout):
    msg = await ws.receive(timeout=timeout)
    if msg.type != WSMsgType.TEXT:
        raise ValueError("closed or non-text")
    data = json.loads(msg.data)
    if type(data) is not dict:
        raise ValueError("invalid object")
    return data


def number(x):
    return type(x) in (int, float) and 0 <= x < 1e16


class Session:
    def __init__(self, mode, log):
        self.mode = mode
        self.sid = secrets.token_hex(16)
        self.log = lambda kind, **kw: log(kind, sid=self.sid, **kw)
        self.seq = 0
        self.leases = {}
        self.video = None
        self.display = 0
        self.active = True
        self.keys = ""

    def grant(self):
        t = now()
        self.leases = {k: v for k, v in self.leases.items() if v > t}
        token = secrets.token_hex(12)
        self.leases[token] = t + .6
        return token

    def check(self, d):
        seq = d.get("seq")
        keys = d.get("keys")
        if not self.active or d.get("sid") != self.sid:
            return "session"
        if type(seq) is not int or seq <= self.seq:
            return "sequence"
        if type(d.get("lease")) is not str or self.leases.get(d["lease"], 0) <= now():
            return "expired"
        if self.mode == "loaded" and (self.video is None or not self.display or now()-self.display > 1):
            return "video"
        if (type(keys) is not str or not re.fullmatch("A?D?R?S?(?:Space)?W?X?", keys)
                or (keys and d.get("event") in ("blur","hidden","expired","idle","focus"))
                or not number(d.get("at")) or not number(d.get("sent"))
                or d["sent"] < d["at"] or d["sent"]-d["at"] > 600
                or d.get("event") not in ("press","repeat","release","orphan","ignored",
                                          "blur","hidden","focus","expired","idle","state")
                or d.get("key") not in ("", "W","A","S","D","X","R","Space")):
            return "payload"
        self.seq, self.keys = seq, keys
        return "ok"


async def control(ws, s, cfg):
    await ws.send_json(dict(sid=s.sid, lease=s.grant()))
    renewal = now()+.1
    deadline = now()+(6 if s.mode == "loaded" else 2)
    pending = {}
    while s.active:
        if now() >= deadline:
            raise TimeoutError("input idle")
        if now() >= renewal:
            await asyncio.wait_for(ws.send_json(dict(lease=s.grant(), ready=bool(s.display),trial=cfg.trial,limit=cfg.speed_stop)), .5)
            renewal = now()+.1
        try:
            data = await read(ws, max(.001, renewal-now()))
        except asyncio.TimeoutError:
            continue
        if data == {"end": s.sid}:
            s.log("pagehide", previous=s.keys)
            return
        if set(data) == {"receipt","received"}:
            seq = data["receipt"]
            if type(seq) is not int or seq not in pending or not number(data.get("received")):
                raise ValueError("bad receipt")
            at, sent = pending.pop(seq)
            received = data["received"]
            if received < sent:
                raise ValueError("bad time")
            s.log("receipt", seq=seq, rtt_ms=received-sent, event_ms=received-at)
            continue
        reason = s.check(data)
        seq = data.get("seq")
        if reason == "ok":
            deadline = now()+1
            pending[seq] = data["at"], data["sent"]
            if len(pending) > 128:
                raise ValueError("missing receipts")
            s.log("input", **{k:data[k] for k in ("seq","keys","event","key","at","sent")})
        else:
            s.log("reject", reason=reason, seq=seq if type(seq) is int else None,
                  event=str(data.get("event"))[:16], key=data.get("key") if data.get("key") in ("W","A","S","D","X","R","Space") else "")
        await asyncio.wait_for(ws.send_json(dict(sid=s.sid, seq=seq if type(seq) is int else None,
                                                 status=reason)), .5)
        if reason != "ok":
            return


async def generate(cfg, inbox):
    index = 0
    due = now()
    while True:
        inbox.put(synthetic(cfg, index))
        index += 1
        due = max(due+1/cfg.fps, now())
        await asyncio.sleep(due-now())


async def displays(ws, s, cfg, pending):
    while s.active:
        ack = await read(ws, 3)
        frame = ack.get("frame")
        if (not pending or type(frame) is not int or frame != next(iter(pending))
                or not number(ack.get("paint")) or not number(ack.get("wall"))
                or (cfg.encoder == "nvenc" and (ack.get("w"),ack.get("h")) != (cfg.width,cfg.height))):
            raise ValueError("invalid display acknowledgment")
        captured, sim_frame = pending.pop(frame)
        if now()-captured > 1:
            raise TimeoutError("late display acknowledgment")
        s.display = now()
        s.log("display", frame=frame, paint=ack["paint"], client_wall=ack["wall"],
              captured=captured, sim_frame=sim_frame, age_bound_ms=1000*(s.display-captured))


async def stream(ws, s, cfg):
    nv = cfg.encoder == "nvenc"
    if nv:
        await ws.send_json(config(cfg))
        if await read(ws, 3) != {"ready":cfg.height}:
            raise ValueError("H.264 decoder unavailable")
    if hasattr(cfg,"navigation"):
        await ws.send_json(dict(navigation=cfg.navigation))
    inbox = Latest()
    source = camera(cfg, inbox, s.log) if cfg.source == "carla" else nullcontext()
    async with Encoder(cfg) if nv else nullcontext() as encoder:
        if not s.active:
            return
        with source, cfg.signal_scope():
            tasks = []
            if cfg.source == "synthetic":
                tasks.append(asyncio.create_task(generate(cfg, inbox)))
            pending = {}
            reader = asyncio.create_task(displays(ws, s, cfg, pending))
            tasks.append(reader)
            last = frame = 0
            due = now()
            try:
                while s.active:
                    for task in tasks:
                        if task.done():
                            await task
                            return
                    t = now()
                    if pending and t-next(iter(pending.values()))[0] > 1:
                        raise TimeoutError("display acknowledgment timeout")
                    if len(pending) >= (3 if nv else 1) or t < due:
                        await asyncio.sleep(.002)
                        continue
                    item = inbox.take()
                    if not item:
                        if t > due+(8 if frame == 0 and hasattr(cfg,"record_video") else 1):
                            raise TimeoutError("camera stalled")
                        await asyncio.sleep(.002)
                        continue
                    due = max(due+1/cfg.fps, t+.8/cfg.fps)
                    count, captured, image = item
                    frame += 1
                    if nv:
                        data = await encoder.encode(image,frame)
                    else:
                        data = await asyncio.to_thread(jpeg,image,cfg.quality,cfg.chroma)
                    if reader.done():
                        await reader
                        return
                    if not s.active:
                        return
                    if now()-captured > .5:
                        raise TimeoutError("old capture")
                    sim_frame = getattr(image,"frame",None)
                    pending[frame] = (captured,sim_frame)
                    s.log("send", frame=frame, captured=captured, dropped=count-last-1,
                          capture_wall_ms=(time.time()-(now()-captured))*1000,
                          sim_frame=sim_frame, size=len(data), encoder=cfg.encoder,
                          outstanding=len(pending))
                    last = count
                    if hasattr(image,"dash"):
                        await asyncio.wait_for(ws.send_json(dict(id=frame,dash=image.dash+cfg.get_hold())), .5)
                        s.log("surround",frame=frame,views=image.frames)
                    await asyncio.wait_for(ws.send_bytes(data), .5)
                    if nv and hasattr(cfg,'record_video') and hasattr(image,'frames'):
                        cfg.record_video(cfg.trial,s.sid,frame,captured,image,data)
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)


def apps(cfg, token, log):
    sessions = {}
    sockets = set()
    origin = f"http://{HOST}:{cfg.control}"

    async def static(req):
        if req.host != origin[7:]:
            raise web.HTTPForbidden()
        return web.FileResponse(ROOT/(req.match_info.get("asset") or "index.html"),
            headers={"Cache-Control":"no-store", "Content-Security-Policy":
                     f"default-src 'self'; connect-src ws://{HOST}:{cfg.control} ws://{HOST}:{cfg.video}; frame-ancestors 'none'"})

    async def endpoint(req):
        video = req.path == "/video"
        if req.headers.get("Origin") != origin or req.host != f"{HOST}:{cfg.video if video else cfg.control}":
            log("deny", reason="origin or host")
            raise web.HTTPForbidden()
        ws = web.WebSocketResponse(max_msg_size=2048, compress=False)
        await ws.prepare(req)
        sockets.add(ws)
        s = None
        try:
            auth = await read(ws, 3)
            if not secrets.compare_digest(token.encode(), str(auth.get("token")).encode(errors="replace")):
                log("deny", reason="auth")
                return ws
            mode = auth.get("mode")
            if video and mode == "loaded":
                linked = sessions.get(str(auth.get("sid")))
                if not linked or linked.mode != mode or linked.video or not linked.active:
                    raise ValueError("bad link")
                s = linked
            else:
                if not video and mode=="loaded" and auth.get("retry"):
                    for _ in range(80):
                        if not sessions:break
                        await asyncio.sleep(.025)
                if sessions or (mode != "observe" if video else mode not in ("mock","loaded")):
                    raise ValueError("busy or invalid mode")
                s = Session(mode, log)
                sessions[s.sid] = s
                if not video and mode=="loaded" and auth.get("restart") is True:
                    s.log("restart_requested")
                    await cfg.new_trial()
            s.log("open", mode=mode, video=video)
            if video:
                s.video = ws
                await stream(ws, s, cfg)
            else:
                await control(ws, s, cfg)
        except (ValueError, TimeoutError, asyncio.TimeoutError, ConnectionError) as exc:
            log("disconnect", reason=str(exc) or ("video timeout" if video else "echo timeout"), sid=s.sid if s else None)
        except Exception as exc:
            log("fault", reason=repr(exc), sid=s.sid if s else None)
            raise
        finally:
            if s:
                s.active = False
                previous = s.keys
                s.keys = ""
                s.log("reset", video=video, previous=previous)
                if video:
                    s.video = None
                if s.video is None:
                    sessions.pop(s.sid, None)
            sockets.discard(ws)
            await ws.close()
        return ws

    async def shutdown(app):
        await asyncio.gather(*(ws.close() for ws in list(sockets)))

    a, b = web.Application(), web.Application()
    a.router.add_get("/", static)
    a.router.add_get(r"/{asset:keys\.mjs|viewer\.mjs|style\.css}", static)
    a.router.add_get("/echo", endpoint)
    b.router.add_get("/video", endpoint)
    for app in (a,b):
        app.on_shutdown.append(shutdown)
    return a,b


async def serve(cfg, token, log):
    stop = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(sig, stop.set)
    runners = []
    try:
        for app, port in zip(apps(cfg, token, log), (cfg.control, cfg.video)):
            runner = web.AppRunner(app, access_log=None, shutdown_timeout=4)
            runners.append(runner)
            await runner.setup()
            await web.TCPSite(runner, HOST, port).start()
        log("ready", config={k:v for k,v in vars(cfg).items() if k not in ('signal_scope','live_client','new_trial','record_video','get_hold')})
        await stop.wait()
    finally:
        for runner in runners:
            await runner.cleanup()


RESOLUTIONS = {"720p": (1280, 720), "1080p": (1920, 1080), "1440p": (2560, 1440),
               "2160p": (3840, 2160), "4k": (3840, 2160)}


def options(args=None):
    p = argparse.ArgumentParser()
    p.add_argument("--source", choices=["synthetic","carla"], default="synthetic")
    p.add_argument("--encoder", choices=("nvenc","jpeg"), default="nvenc",
                   help="H.264 NVENC (default) or explicit JPEG fallback")
    p.add_argument("--mbps", type=int, help="NVENC bitrate in Mbps (default 16 at 1440p, 28 at 4k)")
    p.add_argument("--resolution", choices=RESOLUTIONS,
                   help="Native sensor or synthetic size (default 1440p, 4k = 2160p). "
                        "Cannot be combined with --width or --height.")
    for name, default in dict(width=None,height=None,fps=20,quality=80,control=8765,
                              video=8766,rpc=2000,ego=None).items():
        p.add_argument("--"+name, type=int, default=default)
    p.add_argument("--chroma", choices=("420", "444"), default="420",
                   help="Full-frame JPEG chroma sampling (default 420)")
    p.set_defaults(front_xyz=(2.30, 0.0, 1.16), fov=120)
    p.add_argument("--log", required=True)
    cfg = p.parse_args(args)
    if cfg.width is None and cfg.height is None:
        cfg.resolution = cfg.resolution or "1440p"
        cfg.width, cfg.height = RESOLUTIONS[cfg.resolution]
    elif cfg.resolution is not None:
        p.error("--resolution cannot be combined with --width or --height")
    else:
        width, height = RESOLUTIONS["720p"]
        if cfg.width is None:
            cfg.width = width
        if cfg.height is None:
            cfg.height = height
    if cfg.source == "carla" and (cfg.ego is None or cfg.ego <= 0):
        p.error("Specify the authorized Model 3 ego ID")
    if not (1 <= cfg.width <= 3840 and 1 <= cfg.height <= 2160 and 1 <= cfg.fps <= 60
            and 1 <= cfg.quality <= 100 and cfg.width*9 == cfg.height*16 and cfg.video == cfg.control+1):
        p.error("Invalid 16:9 stream parameters or nonconsecutive ports")
    if cfg.mbps is None:
        cfg.mbps = 8 if cfg.height <= 720 else 12 if cfg.height <= 1080 else 16 if cfg.height <= 1440 else 28
    if not 1 <= cfg.mbps <= 100:
        p.error("--mbps must be between 1 and 100")
    if cfg.encoder == "nvenc" and cfg.height % 2:
        p.error("NVENC requires even dimensions. Use --encoder jpeg for an odd height.")
    return cfg


if __name__ == "__main__":
    cfg = options()
    token = os.environ.pop("B1_TOKEN", "")
    if not re.fullmatch("[a-f0-9]{64}", token):
        raise SystemExit("Set B1_TOKEN to 32 random bytes in lowercase hex")
    os.umask(0o077)
    asyncio.run(serve(cfg, token, Trace(Path(cfg.log))))
