package io.relayharbor.app;

import java.util.*;

/** Times are monotonic. Only front checks enter this state machine. */
final class Watch {
    static final long PERIOD=30000, RETRY=15000, COOL=120000;
    enum Action { WAIT, SEARCH, OTHER, KEEP }
    final long period,retry,cool;
    Watch(){this(PERIOD,RETRY,COOL);}
    Watch(long period,long retry,long cool){this.period=period;this.retry=retry;this.cool=cool;}
    private long next, cooldown;
    private int failures;
    void reset(long now){failures=0;next=now+period;}
    void switched(long now){reset(now);cooldown=now+cool;}
    long delay(long now){return Math.max(0,Math.max(next,cooldown)-now);}
    Action front(boolean enabled,boolean healthy,long now){
        if(!enabled||healthy){reset(now);return Action.WAIT;}
        if(delay(now)>0)return Action.WAIT;
        return Action.SEARCH;
    }
    Action exhausted(boolean cross,long now){
        if(++failures<2){next=now+retry;return Action.WAIT;}
        reset(now);return cross?Action.OTHER:Action.KEEP;
    }
    static long ttl(int value){return value>0?300000:60000;}
    static int band(int ms){return ms<=0?0:ms<=100?1:ms<=200?2:ms<=300?3:4;}
    static final class Cache {
        private final Map<String,Long> expires=new HashMap<>();
        synchronized void put(String key,int ms,long now){expires.put(key,now+ttl(ms));}
        synchronized boolean fresh(String key,long now){return expires.getOrDefault(key,0L)>now;}
        synchronized void clear(){expires.clear();}
    }
}
