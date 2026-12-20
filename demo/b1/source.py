"""Six fixed RGB sensors and a single packed NVENC frame."""
import io
import threading
import time
from contextlib import contextmanager, ExitStack

from PIL import Image, ImageDraw


class Latest:
    def __init__(self):
        self.lock = threading.Lock()
        self.item = None
        self.count = 0

    def put(self, image):
        with self.lock:
            self.count += 1
            self.item = (self.count, time.monotonic(), image)

    def take(self):
        with self.lock:
            item, self.item = self.item, None
            return item


def jpeg(image, quality, chroma="420"):
    if not isinstance(image, Image.Image):
        image = Image.frombytes("RGB", (image.width, image.height),
                                bytes(image.raw_data), "raw", "BGRX")
    buf = io.BytesIO()
    image.save(buf, "JPEG", quality=quality, subsampling={"420": 2, "444": 0}[chroma])
    return buf.getvalue()


def synthetic(cfg, index):
    image = Image.new("RGB", (cfg.width, cfg.height), "#5086be")
    x = index * 12 % cfg.width
    ImageDraw.Draw(image).rectangle((x, 0, x+48, cfg.height), fill="#ffa033")
    return image


def xyz(v):
    return [v.x, v.y, v.z]


@contextmanager
def camera(cfg, inbox, log, api=None):
    if api is None:
        from importlib.metadata import version
        if version("carla") != "1.0":
            raise RuntimeError("Expected CARLA 1.0 wheel")
        import carla as api
    client = cfg.live_client if hasattr(cfg,"live_client") else api.Client("127.0.0.1", cfg.rpc)
    client.set_timeout(4.0)
    local, remote = client.get_client_version(), client.get_server_version()
    log("versions", client=local, server=remote)
    if not local or local != remote:
        raise RuntimeError("Unverified CARLA build")
    world = client.get_world()
    ego = world.get_actor(cfg.ego)
    if not ego or ego.type_id != "vehicle.tesla.model3":
        raise ValueError("Front mount requires an existing Model 3")
    previous = None

    def tick(snapshot):
        nonlocal previous
        try:
            actor = snapshot.find(cfg.ego)
            transform = actor.get_transform()
            r = transform.rotation
            c = ego.get_control()
            log("tick", frame=snapshot.frame, sim=snapshot.timestamp.elapsed_seconds,
                gap=None if previous is None else snapshot.frame-previous-1,
                location=xyz(transform.location), rotation=[r.pitch, r.yaw, r.roll],
                velocity=xyz(actor.get_velocity()), acceleration=xyz(actor.get_acceleration()),
                latest_control=[c.throttle, c.brake, c.steer, c.hand_brake, c.reverse,
                                c.manual_gear_shift, c.gear])
            previous = snapshot.frame
        except Exception as exc:
            log("tick_error", error=str(exc))

    views = [
        ("front", cfg.front_xyz, 0, cfg.fov),
        ("front-left", (1.6,-.95,1.42), -60, 90),
        ("front-right", (1.6,.95,1.42), 60, 90),
        ("rear-left", (-1.3,-.98,1.42), -120, 90),
        ("rear", (-2.35,0,1.16), 180, 90),
        ("rear-right", (-1.3,.98,1.42), 120, 90),
    ]
    lock = threading.Lock()
    images = {}
    def receive(index, image):
        with lock:
            images[index] = image
            if len(images) != 6:
                return
            group = [images[i] for i in range(6)]
            times = [i.timestamp for i in group]
            if max(times)-min(times) > .1:
                return
            images.clear()
            snapshot = world.get_snapshot().find(cfg.ego)
            if snapshot:
                inbox.put(Atlas(group, snapshot, ego.get_control()))

    def destroy(sensor):
        ok = sensor.destroy()
        log("destroy", sensor=sensor.id, ok=ok)
        if not ok:
            raise RuntimeError("Sensor cleanup failed")

    with ExitStack() as cleanup:
        cleanup.callback(world.remove_on_tick, world.on_tick(tick))
        for i,(label,xyz_pos,yaw,fov) in enumerate(views):
            bp = world.get_blueprint_library().find("sensor.camera.rgb")
            scale = 1 if i else 2
            for name,value in dict(image_size_x=cfg.width//3*scale,
                                   image_size_y=cfg.height//3*scale,
                                   fov=fov,sensor_tick=1/cfg.fps).items():
                bp.set_attribute(name,str(value))
            pose = api.Transform(api.Location(*xyz_pos),api.Rotation(yaw=yaw))
            sensor = world.spawn_actor(bp,pose,attach_to=ego)
            cleanup.callback(destroy,sensor)
            log("owned",sensor=sensor.id,ego=cfg.ego,view=label,yaw=yaw,fov=fov)
            cleanup.callback(sensor.stop)
            sensor.listen(lambda image, index=i: receive(index,image))
        yield


class Atlas:
    """Keep the sensor buffers alive until the encoder thread packs their rows."""
    def __init__(self, group, snapshot, control):
        self.images = group
        self.frames = [i.frame for i in group]
        self.frame = self.frames[0]
        self.width = group[1].width*3
        self.height = group[1].height*3
        t = snapshot.get_transform()
        self.dash = [t.location.x,t.location.y,t.rotation.yaw,
                     snapshot.get_velocity().length()*3.6,
                     control.throttle, control.brake, control.steer]

    @property
    def raw_data(self):
        f,l,r,bl,b,br = [memoryview(i.raw_data) for i in self.images]
        stride = self.width//3*4
        rows = []
        for j in range(0,len(f),stride*2):
            off = j//2
            a = l if off<len(l) else r
            off %= len(l)
            rows.extend((f[j:j+2*stride],a[off:off+stride]))
        for j in range(0,len(b),stride):
            rows.extend(v[j:j+stride] for v in (bl,b,br))
        return b"".join(rows)
