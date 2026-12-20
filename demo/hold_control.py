"""Discrete setpoints for the isolated Hold V4 pilot."""
from dataclasses import dataclass
from experiments.smooth_v5 import PARK, NEUTRAL, approach


@dataclass(frozen=True)
class Profile:
    name: str = 'Hold V4'
    pedal: tuple = (-100,-70,-50,-30,-20,-10,-5,-2,0,20,25,30,35,40,50,65,80,100)
    wheel: tuple = (-100,-80,-60,-50,-40,-30,-20,-10,0,10,20,30,40,50,60,80,100)
    timeout: float | None = None
    gas_up: float = 1.
    gas_down: float = .30
    brake_up: float = .50
    brake_down: float = .18
    steer_up: float = 1.2
    steer_down: float = 1.5


def ramp(value, target, dt, up, down):
    if value*target < 0:
        remaining = dt-abs(value)*down
        if remaining < 0:
            return approach(value, 0., dt/down)
        value, dt = 0., remaining
    return approach(value, target, dt/(up if abs(target)>abs(value) else down))


class Gate:
    def __init__(self, profile=Profile()):
        self.profile = profile
        self.stop = ''
        self.sid = None
        self.seq = 0
        self.display = self.last = None
        self.held = {}
        self.park('parked')

    def park(self, reason):
        self.held.clear()
        self.updated = None
        self.phase = self.stop or reason
        self.state = PARK
        self.pedal = self.profile.pedal.index(0)
        self.wheel = self.profile.wheel.index(0)
        self.deadline = None

    def targets(self, now):
        if self.updated is None:
            return [-100,0,0,self.phase]
        return [self.profile.pedal[self.pedal],self.profile.wheel[self.wheel],
                None if self.deadline is None else max(0.,self.deadline-now),self.phase]

    def action(self, now):
        if self.stop:
            self.park(self.stop)
        if self.updated is None:
            return PARK
        if (now-self.last > .55 or now-self.display > .55 or
                any(now-start >= 4.6 for start in self.held.values())):
            self.park('stale')
            return PARK
        if self.deadline is not None and now >= self.deadline:
            self.stop = 'timeout'
            self.park(self.stop)
            return PARK
        dt = max(0.,now-self.updated)
        p = self.profile
        gas, brake, steer = self.state
        pedal = p.pedal[self.pedal]/100
        brake = ramp(brake,max(0.,-pedal),dt,p.brake_up,p.brake_down)
        available = max(0.,dt-self.state[1]*p.brake_down)
        gas = 0. if pedal < 0 or brake else ramp(gas,pedal,available,p.gas_up,p.gas_down)
        steer = ramp(steer,p.wheel[self.wheel]/100,dt,p.steer_up,p.steer_down)
        self.updated += dt
        self.state = gas,brake,steer
        return self.state

    def event(self, kind, data, now):
        if kind == 'open' and data.get('mode') == 'loaded' and not data['video']:
            self.park('waiting')
            self.sid = data['sid']
            self.seq = 0
            self.display = self.last = None
        if self.sid is None or data.get('sid') != self.sid or self.stop:
            return
        if kind in ('disconnect','reject','fault','pagehide','tick_error','reset'):
            self.park(kind)
            self.sid = None
            return
        if kind == 'display':
            self.action(now)
            self.display = data['captured']
            return
        if kind != 'input':
            return
        # Integrate the old state right up to each edge, including short taps.
        self.action(now)
        if data['seq'] != self.seq+1:
            self.park('sequence')
            self.sid = None
            return
        self.seq = data['seq']
        self.last = now
        event, key = data['event'], data['key']
        if event in ('expired','blur','hidden','focus','orphan'):
            self.park(event)
            return
        if self.stop:
            return
        if key == 'Space' and event == 'press':
            self.stop = 'emergency'
            self.park(self.stop)
            return
        if self.updated is None:
            if (event != 'press' or key != 'W' or self.display is None
                    or now-self.display > .4 or data['keys'] != 'W'):
                return
            self.updated = now
            self.state = NEUTRAL
            self.phase = 'active'
        fresh = event == 'press' and key not in self.held
        if fresh:
            self.held[key] = now
        elif event == 'release':
            self.held.pop(key,None)
        if set(self.held) != set(data['keys']):
            self.park('state mismatch')
            return
        if not fresh:
            return
        if key == 'X':
            self.pedal = self.profile.pedal.index(0)
        elif key == 'R':
            self.wheel = self.profile.wheel.index(0)
        elif key in ('W','S'):
            if key == 'W' and 'S' in self.held:
                return
            self.pedal = min(len(self.profile.pedal)-1,max(0,self.pedal+(1 if key=='W' else -1)))
        elif key in ('A','D'):
            self.wheel = min(len(self.profile.wheel)-1,max(0,self.wheel+(1 if key=='D' else -1)))
        else:
            self.park('invalid')
            return
        self.deadline = None if self.profile.timeout is None else now+self.profile.timeout
        if self.profile.pedal[self.pedal]<0:
            self.state = (0.,self.state[1],self.state[2])
