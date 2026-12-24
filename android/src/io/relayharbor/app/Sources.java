package io.relayharbor.app;

import java.net.URI;
import java.util.*;
import java.util.regex.*;

/** Never derive a display name from the subscription URL. */
final class Sources {
    static String key(String url){
        try{
            URI u=new URI(url);
            Profile.require("https".equalsIgnoreCase(u.getScheme())&&u.getHost()!=null&&u.getRawUserInfo()==null
                &&u.getPort()!=0&&u.getPort()<=65535,"订阅请使用有效的 HTTPS 地址");
            return u.getHost().toLowerCase(Locale.ROOT)+(u.getPort()==443||u.getPort()<0?"":":"+u.getPort())
                +(u.getRawPath().isEmpty()?"/":u.getRawPath())+(u.getRawQuery()==null?"":"?"+u.getRawQuery());
        }catch(java.net.URISyntaxException e){throw new Profile.Problem("HTTPS 订阅地址格式有误");}
    }
    static String clean(String raw){
        if(raw==null||raw.length()>512||raw.matches("(?s).*[\\p{Cc}\\p{Cf}\\p{Zl}\\p{Zp}@?#].*")
            ||raw.contains("://")||raw.matches("(?is).*(token|password|passwd|secret|auth|key|session|bearer)[ :=].*"))return "";
        String s=raw.replace('\\','/');
        s=s.substring(s.lastIndexOf('/')+1).trim().replaceFirst("(?i)\\.(ya?ml|txt|conf|json|ini|clash)$","").trim();
        if(s.matches(".*[:=%].*")||s.matches("\\.*")||s.matches("[A-Za-z0-9_-]{24,}"))return "";
        return s.substring(0,s.offsetByCodePoints(0,Math.min(40,s.codePointCount(0,s.length()))));
    }
    private static final Pattern FILE=Pattern.compile("(?i)(?:^|;)\\s*filename(\\*?)\\s*=\\s*(?:\"([^\"]*)\"|([^;]*))");
    static String title(String title,String disposition,String file){
        if(title!=null&&title.length()<=2048)try{
            String t=title.trim();
            if(t.regionMatches(true,0,"base64:",0,7))t=Links.base64(t.substring(7).trim());
            String name=clean(t);
            if(!name.isEmpty())return name;
        }catch(IllegalArgumentException ignored){}
        String plain="";
        if(disposition!=null&&disposition.length()<=4096){
            Matcher m=FILE.matcher(disposition);
            while(m.find()){
                String v=m.group(2)!=null?m.group(2):m.group(3).trim();
                if(m.group(1).isEmpty()){plain=clean(v);continue;}
                String[] parts=v.split("'",3);
                if(parts.length==3&&parts[0].equalsIgnoreCase("UTF-8"))try{
                    String name=clean(Links.decode(parts[2]));
                    if(!name.isEmpty())return name;
                }catch(IllegalArgumentException ignored){}
            }
        }
        return plain.isEmpty()?clean(file):plain;
    }
}
