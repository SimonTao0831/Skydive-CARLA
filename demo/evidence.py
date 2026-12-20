"""Passive evidence for Surround trials. No changes to driver feedback."""
from contextlib import ExitStack
import json, queue, shutil, threading, time
import carla


class Evidence:
    def __init__(self, dest, trace):
        self.dest, self.trace = dest, trace
        self.sensors = ExitStack()
        self.frames = queue.Queue(maxsize=80)
        self.writer = threading.Thread(target=self.write, daemon=True)
        self.writer.start()

    def attach(self, world, ego, trial):
        self.detach()
        def callback(event):
            try:
                d = dict(trial=trial, ego=ego.id, frame=event.frame, sim=event.timestamp)
                if isinstance(event, carla.CollisionEvent):
                    v = event.normal_impulse
                    self.trace('collision', **d, other=event.other_actor.id,
                               actor_type=event.other_actor.type_id, impulse=[v.x,v.y,v.z])
                else:
                    marks = [dict(type=str(m.type), color=str(m.color)) for m in event.crossed_lane_markings]
                    self.trace('lane_invasion', **d, markings=marks)
            except Exception as exc:
                self.trace('sensor_error', trial=trial, error=repr(exc))
        with ExitStack() as pending:
            for kind in ['collision','lane_invasion']:
                bp = world.get_blueprint_library().find('sensor.other.'+kind)
                sensor = world.spawn_actor(bp, carla.Transform(), attach_to=ego)
                pending.callback(sensor.destroy)
                sensor.listen(callback)
                pending.callback(sensor.stop)
                self.trace('sensor_ready',trial=trial,ego=ego.id,sensor=sensor.id,category=kind)
            self.sensors = pending.pop_all()

    def detach(self):
        self.sensors.close()

    def video(self, trial, sid, number, captured, image, data):
        try:
            self.frames.put_nowait((trial,sid,number,captured,image.frames,data))
        except queue.Full:
            self.trace('video_drop',trial=trial,sid=sid,frame=number)

    def write(self):
        current = None
        files = ExitStack()
        try:
            while True:
                packet = self.frames.get()
                if packet is None:
                    return
                trial,sid,number,captured,views,data = packet
                try:
                    if (trial,sid) != current:
                        files.close()
                        current = (trial,sid)
                        video = None
                        base = self.dest / f'trial{trial}-{sid[:12]}'
                        index = files.enter_context(base.with_suffix('.jsonl').open('x'))
                        video = files.enter_context(base.with_suffix('.h264').open('xb',buffering=0))
                        self.trace('video_start',trial=trial,sid=sid,file=base.name)
                    if video is None:
                        continue
                    if number % 100 == 1 and shutil.disk_usage(self.dest).free < 10*1024**3:
                        raise OSError('Recording space reserve reached')
                    assert int.from_bytes(data[:4],'big')==number
                    offset = video.tell()
                    size = video.write(memoryview(data)[5:])
                    if size != len(data)-5:
                        raise OSError('Short write')
                    print(json.dumps(dict(trial=trial,sid=sid,frame=number,sim_frame=views[0],
                          views=views,captured=captured,offset=offset,size=size,key=bool(data[4]))),
                          file=index,flush=True)
                except Exception as exc:
                    video = None
                    self.trace('video_error',trial=trial,sid=sid,frame=number,error=repr(exc))
        finally:
            files.close()

    def close(self):
        self.frames.put(None)
        self.writer.join()
        self.detach()
