from route import build, demo_signals
"""Manual-stop junction trial. Never binds an existing ego."""
import asyncio, carla, math, time, threading, os, secrets, sys
from pathlib import Path
from b1 import server
root=Path(__file__).resolve().parent
clock=time.monotonic

from hold_control import Gate, Profile

async def main(*, initial_trial=41, session_token=None, record=True):
    os.umask(0o077)
    dest=root/sys.argv[1];dest.mkdir()
    trace=server.Trace(dest/'stream.jsonl')
    profile = Profile()
    trace("profile", **vars(profile))
    token=session_token or secrets.token_hex(32)
    path=dest/"manual.token"
    c=carla.Client('127.0.0.1',2570);c.set_timeout(6)
    assert c.get_server_version()==c.get_client_version()=='1.0'
    w=c.get_world();m=w.get_map()
    assert m.name.endswith('Town10HD_Opt') and not list(w.get_actors().filter('vehicle.*'))
    origin,nav,spec=build(w)
    v=w.spawn_actor(w.get_blueprint_library().find('vehicle.tesla.model3'),origin)
    lock=threading.Lock();g=Gate(profile);cancel=threading.Event();worker=None;app=None
    trial=initial_trial
    evidence=None
    restart=threading.Event()
    async def new_trial():
        restart.set()
        while restart.is_set() and not cancel.is_set():
            await asyncio.sleep(.025)
        if cancel.is_set():
            raise ValueError("Trial unavailable")

    def log(kind,**d):
        if kind!='tick':
            with lock:g.event(kind,d,clock())
        trace(kind,trial=trial,**d)
    def drive():
        nonlocal v,g,trial
        stop_file=dest/"STOP"
        try:
            while not cancel.is_set():
                p=v.get_location();speed=v.get_velocity().length();t=clock()
                with lock:
                    if speed>9 and not g.stop:
                        trace('speed_stop',trial=trial,speed=speed)
                        g.stop='speed'
                    if restart.is_set():g.park('restart')
                    if stop_file.exists():g.stop='operator'
                    a,b,s=g.action(t);seq=g.seq;stop=g.stop; phase=g.phase; sid=g.sid
                    targets=g.targets(t)
                v.apply_control(carla.VehicleControl(throttle=a,brake=b,steer=s))
                trace('applied',trial=trial,sid=sid,phase=phase,seq=seq,targets=targets,gas=a,brake=b,steer=s,speed=speed,position=[p.x,p.y,p.z],stop=stop)
                if stop=='operator':break
                if restart.is_set() and speed<.03:
                    trace('trial_end',trial=trial,speed=speed,position=[p.x,p.y,p.z])
                    if evidence:evidence.detach()
                    if not v.destroy():raise RuntimeError('Could not retire vehicle')
                    v=w.spawn_actor(w.get_blueprint_library().find('vehicle.tesla.model3'),origin)
                    v.apply_control(carla.VehicleControl(brake=1.))
                    cfg.ego=v.id
                    cancel.wait(.8)
                    with lock:
                        g=Gate(profile)
                        trial+=1
                        cfg.trial=trial
                        cfg.speed_stop=False
                    if evidence:evidence.attach(w,v,trial)
                    trace('trial_start',trial=trial,ego=v.id)
                    restart.clear()
                elif stop=='speed':cfg.speed_stop=True
                cancel.wait(.02)
        finally:
            v.apply_control(carla.VehicleControl(brake=1.))
            cancel.set()
    try:
        v.apply_control(carla.VehicleControl(brake=1.))
        cfg=server.options(['--source','carla','--width','2880','--height','1620','--mbps','22','--ego',str(v.id),'--rpc','2570','--control','46228','--video','46229','--log',str(dest/'stream.jsonl')])
        assert cfg.width==2880 and cfg.height==1620 and cfg.fov==120
        if record:
            from evidence import Evidence
            evidence=Evidence(dest,trace)
            evidence.attach(w,v,trial)
            cfg.record_video=evidence.video
        def get_hold():
            with lock:return g.targets(clock())
        cfg.get_hold=get_hold
        cfg.live_client=c
        cfg.new_trial=new_trial
        cfg.trial=trial
        cfg.speed_stop=False
        trace('trial_start',trial=trial,ego=v.id)
        cfg.navigation=nav
        cfg.signal_scope=lambda:demo_signals(w,log)
        app=asyncio.create_task(server.serve(cfg,token,log))
        await asyncio.sleep(.5)
        if app.done():await app;return
        worker=threading.Thread(target=drive); worker.start()
        path.open('x').write(token)
        (dest/'link').open('x').write('http://127.0.0.1:46228/?loaded#'+token+'\n')
        print('READY',v.id,flush=True)
        while not cancel.is_set() and not app.done():await asyncio.sleep(.1)
        if app.done():await app
    finally:
        cancel.set()
        if worker:worker.join(3)
        if path.exists() and path.read_text()==token:
            path.unlink()
            (dest/'link').unlink(missing_ok=True)
        v.apply_control(carla.VehicleControl(brake=1.))
        await asyncio.sleep(1)
        if app and not app.done():
            app.cancel()
            await asyncio.gather(app,return_exceptions=True)
        if evidence:evidence.close()
        trace('end',speed=v.get_velocity().length(),destroyed=v.destroy())
        print('END',g.stop,flush=True)
if __name__=='__main__': asyncio.run(main())
