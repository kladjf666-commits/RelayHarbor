package io.relayharbor.app;

import java.util.*;

/** Only the fields owned by one subscription. Residential settings and application policy stay global. */
class Subscription {
    String id="",name="",yaml="",url="",label="",document="",front="";
    long refreshed;
    Usage usage=Usage.parse(null);
    final Map<String,String> choices=new LinkedHashMap<>();

    void copyFrom(Subscription other){
        if(other==this)return;
        id=other.id;name=other.name;yaml=other.yaml;url=other.url;label=other.label;
        document=other.document;front=other.front;refreshed=other.refreshed;usage=other.usage;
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
