"""One isolated simulator. All times are host monotonic seconds."""
import re

BRAKE = (0., 1., 0.)
COAST = (0., 0., 0.)

def parse(text):
    if type(text) is not str or len(text)>40 or not re.fullmatch(r' *[+-]?[0-9]{1,3} +[+-]?[0-9]{1,3} +[0-9]{3,4} *',text):
        return None
    u,s,ms=map(int,text.split())
    if abs(u)>100 or abs(s)>100 or not 100<=ms<=2000:
        return None
    return u,s,ms

class Gate:
    def __init__(self):
        self.stop=''
        self.sid=None
        self.display=self.last=self.start=None
        self.seq=self.packet=0
        self.phase='parked'
        self.command=None

    def park(self,reason):
        self.command=None
        self.phase=reason

    def event(self,kind,d,t):
        if kind=='open' and d.get('mode')=='loaded' and not d['video']:
            self.__init__()
            self.sid=d['sid']
        if self.sid is None or d.get('sid')!=self.sid:return
        if kind in ('disconnect','fault','tick_error','pagehide','reject','reset'):
            self.park(kind)
            self.sid=None
        elif kind=='display':
            self.display=d['captured']
        elif kind=='input':
            seq=d['seq']
            if seq!=self.packet+1:
                self.park('sequence')
                self.sid=None
                return
            self.packet=seq
            self.last=t
            event=d['event']
            if event=='idle':return
            self.seq=seq
            if event!='command':
                self.park(event)
                return
            self.command=parse(d['value'])
            if not self.command or self.display is None or t-self.display>.55:
                self.park('invalid_or_stale')
                return
            self.start=t
            self.phase='active'

    def action(self,t):
        if self.stop or not self.command:return BRAKE
        if t-self.display>.55 or t-self.last>.55:
            self.park('stale_stream')
            return BRAKE
        u,s,ms=self.command
        if t-self.start>=2.5:
            self.park('idle_brake')
            return BRAKE
        if t-self.start>=ms/1000:
            self.phase='coast'
            return COAST
        return (max(u,0)/100,max(-u,0)/100,s/100)
