"""Time-based shared WASD input for an isolated CARLA simulator trial."""
from dataclasses import dataclass

PARK = (0., 1., 0.)
NEUTRAL = (0., 0., 0.)


@dataclass(frozen=True)
class Profile:
    # Rise time spans the active band. Release uses the original full-scale rate.
    throttle_floor: float = 0.
    throttle_limit: float = 1.
    throttle_up: float = 3.
    throttle_down: float = .30
    brake_up: float = .50
    brake_down: float = .18
    steer_limit: float = 1.0
    steer_up: float = 1.2
    steer_down: float = 1.5
    throttle_curve: tuple = (
        (0., 0.), (.1, .22), (.3, .25), (.5, .30), (1., .35),
        (1.5, .45), (2., .60), (2.5, .80), (3., 1.),
    )


SMOOTH_V5 = Profile()


def advance_throttle(gas, seconds, p):
    if not p.throttle_curve:
        rate = (p.throttle_limit - p.throttle_floor) / p.throttle_up
        return min(p.throttle_limit, max(p.throttle_floor, gas) + seconds * rate)
    # Resume from the current pedal position if W returns during release.
    for (t0, y0), (t1, y1) in zip(p.throttle_curve, p.throttle_curve[1:]):
        if gas < y1:
            rate = (y1-y0)/(t1-t0)
            remaining = (y1-gas)/rate
            if seconds < remaining:
                return gas + rate*seconds
            seconds -= remaining
            gas = y1
    return p.throttle_limit


def approach(value, target, step):
    return min(value+step, target) if value < target else max(value-step, target)


def integrate(state, keys, dt, p):
    gas, brake, wheel = state
    if 'S' in keys:
        gas = 0.
        brake = min(1., brake+dt/p.brake_up)
    else:
        # Finish releasing the brake before applying any throttle.
        available = max(0., dt-brake*p.brake_down)
        brake = max(0., brake-dt/p.brake_down)
        if 'W' in keys:
            if brake == 0:
                gas = advance_throttle(gas, available, p)
            else:
                gas = 0.
        else:
            gas = max(0., gas-dt/p.throttle_down)
    direction = int('D' in keys)-int('A' in keys)
    if direction*wheel < 0:
        # Unwind first, using only the remaining time to turn the other way.
        back = abs(wheel)*p.steer_down/p.steer_limit
        if dt >= back:
            wheel, dt = 0., dt-back
        else:
            direction = 0
    speed = p.steer_limit/(p.steer_up if direction else p.steer_down)
    wheel = approach(wheel, direction*p.steer_limit, dt*speed)
    return gas, brake, wheel


class Gate:
    def __init__(self, profile=SMOOTH_V5):
        self.profile = profile
        self.stop = ''
        self.sid = None
        self.seq = 0
        self.display = self.last = self.updated = None
        self.held = {}
        self.state = PARK
        self.phase = 'parked'

    def park(self, reason):
        self.held.clear()
        self.updated = None
        self.phase = reason
        self.state = PARK

    def action(self, now):
        if self.stop:
            self.park(self.stop)
        if self.updated is None:
            return PARK
        if (now-self.last > .55 or now-self.display > .55 or
                any(now-start >= 4.6 for start in self.held.values())):
            self.park('stale')
            return PARK
        dt = max(0., now-self.updated)
        self.state = integrate(self.state, self.held, dt, self.profile)
        self.updated += dt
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
        if self.updated is None:
            if (event != 'press' or key != 'W' or self.display is None
                    or now-self.display > .4 or 'S' in data['keys']):
                return
            self.updated = now
            self.state = NEUTRAL
            self.phase = 'active'
        if event == 'press':
            self.held.setdefault(key, now)
        elif event == 'release':
            self.held.pop(key, None)
        if set(self.held) != set(data['keys']):
            self.park('state mismatch')
        elif 'S' in self.held:
            self.state = (0., self.state[1], self.state[2])
