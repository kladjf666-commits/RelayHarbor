package io.relayharbor.app;


import java.util.Locale;

/** Provider-reported bytes and Unix expiry. Negative values mean unavailable. */
final class Usage {
    final long up,down,total,expires;
    Usage(long up,long down,long total,long expires){
        this.up=up;this.down=down;this.total=total;this.expires=expires;
    }
    static Usage parse(String header){
        long up=-1,down=-1,total=-1,expiry=-1;
        if(header!=null)for(String token:header.split("[;,]")){
            String[] parts=token.split("=",2);
            if(parts.length!=2)continue;
            long number;
            try{number=Long.parseLong(parts[1].trim());}catch(NumberFormatException ignored){continue;}
            if(number<0)continue;
            switch(parts[0].trim().toLowerCase(Locale.ROOT)){
                case "upload":up=number;break;
                case "download":down=number;break;
                case "total":total=number==0?-1:number;break;
                case "expire":
                    if(number>0 && number<253402300800L)expiry=number*1000;
                    else if(number>=1000000000000L&&number<253402300800000L)expiry=number;
                    break;
            }
        }
        return new Usage(up,down,total,expiry);
    }
    long used(){return up<0||down<0||up>Long.MAX_VALUE-down?-1:up+down;}
    long remaining(){return total>0&&used()>=0?Math.max(0,total-used()):-1;}
    int percent(){return remaining()<0?-1:(int)Math.min(100,Math.round(100.0*used()/total));}
    static String bytes(long n){
        if(n<0)return "未提供";
        if(n<1024)return n+" B";
        int unit=0;
        double value=n;
        String[] units={"B","KiB","MiB","GiB","TiB","PiB","EiB"};
        while(value>=1024&&unit<units.length-1){value/=1024;unit++;}
        return String.format(Locale.ROOT,"%.2f %s",value,units[unit]);
    }
    // Each half of the CMFA traffic word encodes one direction in scaled units.
    static long unpack(long word){
        int scale=(int)((word>>>30)&3);
        long value=word&0x3fffffffL;
        return scale==0?value:(value<<(10*scale))/100;
    }
}
