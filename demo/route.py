import carla,json,math
from pathlib import Path
from navigation import navigation
from contextlib import contextmanager

def build(world):
    town=world.get_map()
    assert town.name.endswith('Town10HD_Opt')
    ref=town.get_spawn_points()[17]
    nav=navigation(town,ref.location)
    assert nav['turns']==[32,90] and len(nav['route'])==133
    start=14
    nav['route']=nav['route'][start:]
    nav['turns']=[i-start for i in nav['turns']]
    points=[];arc=[0.];exits=[]
    for i,(x,y) in enumerate(nav['route']):
        q=town.get_waypoint(carla.Location(x,y,0))
        if i==0:
            origin=q.transform
            origin.location.z=ref.location.z
        if i:
            arc.append(arc[-1]+math.hypot(x-points[-1][0],y-points[-1][1]))
            if points[-1][-1] is not None and not q.is_junction: exits.append(i)
        points.append([x,y,q.transform.rotation.yaw,q.road_id,q.lane_id,q.lane_width,q.junction_id if q.is_junction else None])
    assert exits==[43,101] and [points[i][-1] for i in nav['turns']]==[468,895]
    nav['exits']=exits
    for i,j in zip(nav['turns'],exits):
        assert 75<(points[j][2]-points[i-3][2])%360<105
    return origin,nav,dict(points=points,arc_m=arc)

if __name__=='__main__':
    c=carla.Client('127.0.0.1',2570);c.set_timeout(6)
    o,n,r=build(c.get_world())
    print(o,n['turns'],n['exits'],r['arc_m'][-1])
    Path('plan.json').write_text(json.dumps(r))
    Path('nav.json').write_text(json.dumps(n))

@contextmanager
def demo_signals(world,log):
    signals=world.get_actors().filter('traffic.traffic_light*')
    signal,=[a for a in signals if any(w.road_id==4 and w.lane_id==-2 and abs(w.transform.location.x+21.8)<1 for w in a.get_stop_waypoints())]
    group=signal.get_group_traffic_lights()
    assert len(group)==2
    old={a.id:a.get_red_time() for a in group}
    assert all(v==2 for v in old.values())
    try:
        for a in group:a.set_red_time(1.)
        log('demo_red',ids=list(old),seconds=1)
        yield
    finally:
        for a in group:a.set_red_time(old[a.id])
        log('demo_red_restore',ids=list(old),seconds=2)
