"""Read-only route for the Town10HD spawn 17 display."""
from collections import defaultdict

def navigation(town, origin):
    def point(w):
        p = w.transform.location
        return [round(p.x,2), round(p.y,2)]

    def walk(w, path, turns):
        if len(path)>165:
            return
        path = path + [point(w)]
        if w.is_junction and (not turns or turns[-1][0]!=w.junction_id):
            if len(turns)==2 or w.junction_id != (468,895)[len(turns)]:
                return
            turns = turns + [(w.junction_id,len(path)-1)]
        if len(turns)==2 and w.road_id==12 and w.lane_id==1 and point(w)[0]>=-10:
            return path, turns
        for child in w.next(1.0):
            result = walk(child,path,turns)
            if result:
                return result

    route, turns = walk(town.get_waypoint(origin), [], [])
    roads = defaultdict(list)
    for w in town.generate_waypoints(1.5):
        x,y = point(w)
        if -150<x<100 and 0<y<200:
            roads[w.road_id,w.section_id,w.lane_id].append((round(w.s,2),x,y))
    lines = []
    for group in roads.values():
        last = -100
        for s,x,y in sorted(group):
            if s-last>3:
                lines.append([])
            lines[-1].append([x,y])
            last = s
    return dict(roads=lines,route=route,turns=[n for _,n in turns])
