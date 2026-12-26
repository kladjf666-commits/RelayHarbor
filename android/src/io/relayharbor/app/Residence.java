package io.relayharbor.app;

import java.util.*;

/** A global residential exit. The front always comes from the active subscription. */
final class Residence {
    static final Residence EMPTY=new Residence("","","","1080","SOCKS5","","");
    final String id,name,host,port,protocol,user,pass;

    Residence(String id,String name,String host,String port,String protocol,String user,String pass){
        this.id=id;this.name=name;this.host=host;this.port=port;
        this.protocol=protocol;this.user=user;this.pass=pass;
    }
    String title(){return name.isEmpty()?host+" · "+port:name;}
    String subtitle(){return name.isEmpty()?protocol:protocol+" · "+host+" · "+port;}
    boolean sameConnection(Residence other){
        return host.equals(other.host)&&port.equals(other.port)&&protocol.equals(other.protocol)
            &&user.equals(other.user)&&pass.equals(other.pass);
    }
    void validate(){
        Profile.require(!id.isEmpty(),"请选择住宅配置");
        Profile.require(name.length()<=40&&!name.matches("(?s).*\\p{Cntrl}.*"),"配置名称限 40 个字符且不能含换行");
        Profile.require(!host.isEmpty()&&!host.matches("(?s).*[\\s/@?#].*")&&(!host.contains(":")||host.indexOf(':')!=host.lastIndexOf(':')),"请填写主机名或 IP，端口请单独填写");
        Profile.require(port.matches("[0-9]{1,5}")&&Integer.parseInt(port)>0&&Integer.parseInt(port)<=65535,"端口范围为 1 至 65535");
        Profile.require(Arrays.asList("SOCKS5","HTTP","HTTPS").contains(protocol),"请选择住宅协议");
    }
}
