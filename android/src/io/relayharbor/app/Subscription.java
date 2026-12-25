package io.relayharbor.app;

import java.util.*;

/** Only the fields owned by one subscription. Residential settings and application policy stay global. */
class Subscription {
    String id="",name="",yaml="",url="",label="",document="",homeGroup="";
    long refreshed;
    boolean manualName;
    void autoName(String candidate){
        if(!manualName&&!candidate.isEmpty())name=candidate;
    }
    Usage usage=Usage.parse(null);
    final Set<String> favorites=new LinkedHashSet<>();
    final Map<String,String> choices=new LinkedHashMap<>();

    void copyFrom(Subscription other){
        if(other==this)return;
        manualName=other.manualName;id=other.id;name=other.name;yaml=other.yaml;url=other.url;label=other.label;
        document=other.document;homeGroup=other.homeGroup;refreshed=other.refreshed;usage=other.usage;
        favorites.clear();favorites.addAll(other.favorites);
        choices.clear();choices.putAll(other.choices);
    }
    String title(){
        if(!name.isEmpty())return name;
        return url.isEmpty()?"本地订阅":"在线订阅";
    }
    String balance(){
        return usage.remaining()>=0?"剩余 "+Usage.bytes(usage.remaining()):
            usage.used()>=0?"已用 "+Usage.bytes(usage.used()):"";
    }
}
