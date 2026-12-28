"""Synthetic fixtures for the offline WinUI test. No real credentials or network calls."""
from datetime import datetime, timedelta
from urllib.parse import urlsplit
import oura_link as service
from oura_health import profiles

def install():
    def connect(user, secret, mode="sleep"):
        return dict(client="dummy",secret="dummy",mode=mode,scopes=list(profiles[mode]),
                    access="fake",refresh="fake",expires=2**40)

    def read(path, *, access):
        assert access == "fake"
        key=urlsplit(path).path.split("/")[-1]
        if key=="personal_info":
            return dict(age=29,weight=67.5,height=1.76,email="example@example.invalid")
        now=datetime.now().astimezone()
        records=[]
        for i in range(7):
            day=now-timedelta(days=6-i)
            end=day.replace(hour=7,minute=22) if day.hour>=8 else day-timedelta(minutes=1)
            start=end-timedelta(minutes=[430,460,450,510,385,510,470][i])
            stamp=(day-timedelta(seconds=30)).isoformat()
            dt=dict(start_datetime=(end-timedelta(minutes=25+i)).isoformat(),end_datetime=end.isoformat())
            sample={
                "sleep":dict(id="fake-%d"%i,type="long_sleep",bedtime_start=start.isoformat(),
                    bedtime_end=end.isoformat(),total_sleep_duration=int((end-start).total_seconds())-600),
                "daily_sleep":dict(score=80+i),
                "daily_activity":dict(steps=[3400,9654,4567,7940,8940,5203,8536][i],score=72+i,active_calories=350),
                "daily_readiness":dict(score=85+i),
                "daily_stress":dict(stress_high=[0,5400,3600,2700,4500,900,1800][i],recovery_high=(i%4+1)*900),
                "daily_spo2":dict(spo2_percentage=dict(average=97.2+i%2)),
                "daily_cardiovascular_age":dict(vascular_age=28),
                "vO2_max":dict(vo2_max=43.5),
                "heartrate":dict(timestamp=stamp,bpm=[76,85,88,56,71,65,72][i]),
                "session":dt,"workout":dt,
                "enhanced_tag":dict(start_day=day.date().isoformat(),comment="never forward"),
                "ring_configuration":dict(hardware_type="or5",size=9,firmware_version="0.0.1"),
            }[key]
            if key=="workout" and i%2:continue
            if key=="session" and i not in (2,5):continue
            records.append(dict(day=day.date().isoformat(),**sample))
        return dict(data=records)
    service.connect=connect
    service.request=read


def synthetic_observation(db):
    from oura_watch import observe
    now=datetime.now().astimezone().replace(hour=8,minute=2,second=0,microsecond=0)-timedelta(days=1)
    with db.edit() as data:
        w=data["oura"]["wake"]
        if w.get("on") and not w.get("checked"):
            observe(w,{},now-timedelta(minutes=3),False)
            observe(w,{str(now.date()):(25920,int(now.timestamp())-94,"sample")},now,True)
            w.update(checked=int(datetime.now().timestamp()),due=int(datetime.now().timestamp())+120)
