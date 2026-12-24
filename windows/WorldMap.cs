using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Shapes;

namespace RelayHarbor.Standalone {
 // Original, deliberately generalized coast outlines in lon/lat. No tile server or location service.
 internal static class AtlasGeography {
    const string Outline=@"
-168 66 -163 70 -150 71 -137 69 -128 70 -121 69 -115 68 -108 67 -99 68 -94 64 -89 69 -83 67 -87 62 -94 60 -95 57 -89 56 -82 52 -79 55 -77 60 -78 63 -70 61 -64 59 -60 54 -56 51 -64 50 -69 47 -60 46 -66 44 -71 42 -74 40 -76 35 -81 31 -80 26 -82 25 -84 30 -90 29 -94 30 -97 26 -97 21 -94 18 -91 19 -90 22 -87 21 -89 16 -85 16 -83 13 -82 9 -78 9 -77 7 -83 8 -87 12 -93 15 -102 18 -106 22 -109 27 -114 31 -110 23 -114 26 -117 32 -122 37 -125 43 -124 48 -129 53 -133 56 -141 60 -149 61 -152 58 -162 55 -169 54 -158 58 -166 60 -161 64 -168 65
-81 8 -73 12 -64 10 -60 8 -51 4 -50 0 -44 -2 -35 -6 -39 -15 -41 -21 -47 -24 -52 -32 -58 -38 -64 -41 -66 -48 -69 -52 -65 -55 -73 -54 -76 -47 -73 -38 -71 -30 -70 -19 -76 -14 -81 -5 -80 0 -77 4
-73 78 -66 82 -44 84 -22 82 -12 76 -20 70 -24 66 -44 60 -52 64 -56 72 -65 76
-82 73 -71 73 -62 69 -66 66 -63 63 -69 63 -76 68 -82 69
-119 76 -110 78 -100 74 -105 70 -116 71
-94 81 -80 83 -71 80 -86 75
-84 22 -79 23 -74 20 -79 20
-75 19 -69 20 -68 18 -73 18
-17 15 -16 24 -10 30 -6 36 5 37 10 37 12 33 20 32 24 32 32 31 35 26 38 20 43 12 51 12 49 6 44 0 40 -6 40 -14 35 -20 36 -25 31 -30 26 -34 19 -35 15 -29 12 -19 13 -10 9 -4 9 3 5 5 -1 5 -8 4 -15 10
44 -25 43 -20 46 -16 50 -12 50 -17 47 -24
-10 36 -9 43 -2 43 -5 48 1 50 6 54 8 57 12 55 10 53 16 54 22 55 24 59 30 60 23 60 22 65 25 66 21 66 17 62 19 58 14 55 11 59 6 58 5 62 12 66 20 70 28 71 34 69 41 67 40 65 34 66 38 64 43 66 47 67 55 69 66 69 69 73 73 69 79 73 92 76 104 77 115 73 124 73 133 71 142 73 150 71 162 69 171 70 181 68 190 66 182 64 177 65 172 61 164 60 163 56 160 53 156 51 155 56 159 61 150 60 145 59 139 56 137 53 142 51 140 47 136 44 132 43 129 41 130 38 129 35 126 34 126 37 124 39 125 40 121 39 122 41 118 39 119 37 122.6 37 120 35 121.8 31.5 121.3 29 119 25 116 23 114 22.4 110.4 21 109 21.5 106 20 107 17 109.4 13 108 10.5 105 8.6 104 10.6 102.8 12 100.5 13.6 99.8 10 102 6 104.3 1.5 103.6 1.2 101 3.5 99 7 98 11 97.5 16 94.5 16 92 21 89 22 86 20 81 16 80 10 77 8 75 13 73 19 69 22 67 24 61 25 56 27 52 28 48 30 51 25 55 25 57 23 60 22 58 18 51 16 45 13 43 14 40 21 35 28 34 32 36 36 31 36 26 37 27 40 33 42 39 41 42 42 37 45 30 46 28 43 24 40 23 37 21 38 19 41 14 45 13 44 16 41 18 40 16 38 12 42 9 44 4 43 1 41 -1 38 -6 36
-8 50 -5 52 -6 55 -6 58 -3 58 0 54 2 52 -1 51
-11 52 -10 55 -6 55 -6 52
-24 64 -22 67 -15 67 -13 64
10 38 15 38 15 36
-1 41 1 41 0 40
130 31 129.5 33 131 34 132 33 131.5 31
131 34 133 35.5 136 35.5 139 37 140 40 141 41.5 142 39 141 35.7 139 35 136 34 135 33.4 134 34.5
132 33.4 134 34 134.6 33.5 132.7 32.7
140 41.6 140.2 43 142 45.6 145.7 44 144 42.9 143 42 141 43
142 46 142 53 144 54 143.5 49 144 46.8
120 22 120.1 23.5 121.5 25.3 122 25 121.5 23 120.8 21.8
108.6 19 110.6 20.1 111 19 109.4 18.1
119.9 18.5 122 18.4 122 15 124 13 121 13 120 14.6
117 8 119.6 11.8 120 10.5
122 11 125 12 125 10 123 9
122 7 126 9.5 126 6 124 5.5
109 1 112 2 116 7 119 7 117 3 118 0 116 -4 113 -3 110 -3
95.2 5.8 98 5 104 0 106 -5.5 104 -5.8 100 -2 97 2
105 -6 108 -6.2 111 -6.7 114 -7.6 114 -8.6 109 -7.8
115 -8 122 -8 128 -9 123 -9.4
119 -5 120 0 121 1.5 125 1 121 0 123 -4 121 -3
131 -1 135 -2 141 -2 148 -6 151 -10 143 -8 140 -8 137 -5 132 -4
113 -22 115 -20 121 -18 125 -14 129 -15 131 -12 136 -12 139 -18 142 -11 144 -14 146 -19 152 -25 153 -29 151 -34 147 -38 141 -38 137 -34 133 -32 128 -31 122 -34 116 -35 114 -30
144 -41 148 -41 147 -44 145 -43
173 -35 176 -37 178 -38 176 -41 174 -40
173 -41 174 -42 168 -47 166 -45
80 10 82 7 81 6 80 7
-180 -72 -140 -75 -90 -72 -62 -63 -65 -73 -25 -74 0 -70 45 -67 100 -66 150 -70 180 -72 180 -90 -180 -90";
    internal static readonly List<Point[]> Land=new List<Point[]>();
    static AtlasGeography(){
        foreach(var line in Outline.Trim().Split('\n')){
            var values=line.Trim().Split(' ');
            var pts=new Point[values.Length/2];
            for(int i=0;i<pts.Length;i++)
                pts[i]=new Point(Double.Parse(values[i*2],CultureInfo.InvariantCulture),Double.Parse(values[i*2+1],CultureInfo.InvariantCulture));
            Land.Add(pts);
        }
    }
    internal sealed class Site {
        public string Name;
        public Point Position;
        readonly string[] words;
        public Site(double lon,double lat,string aliases){
            Position=new Point(lon,lat); words=aliases.Split('|'); Name=words[0];
        }
        public bool Matches(string name){
            foreach(string w in words){
                if(w[0]>127){if(name.Contains(w))return true;continue;}
                for(int i=name.IndexOf(w,StringComparison.Ordinal);i>=0;i=name.IndexOf(w,i+1,StringComparison.Ordinal)){
                    int end=i+w.Length;
                    if((i==0||!Letter(name[i-1]))&&(end==name.Length||!Letter(name[end])))return true;
                }
            }
            return false;
        }
        static bool Letter(char c){return c>='A'&&c<='Z';}
    }
    static readonly Site[] sites={
        new Site(103.82,1.35,"新加坡|狮城|SINGAPORE|SG|SIN|🇸🇬"),
        new Site(139.7,35.7,"东京|東京|TOKYO|TYO|NRT|HND"),new Site(135.5,34.7,"大阪|OSAKA|KIX"),
        new Site(114.17,22.3,"香港|HONG KONG|HONGKONG|HK|HKG|🇭🇰"),
        new Site(113.54,22.2,"澳门|澳門|MACAU|MO|🇲🇴"),new Site(121.56,25.03,"台北|臺北|TAIPEI|TPE"),
        new Site(127,37.56,"首尔|首爾|SEOUL|ICN"),new Site(100.5,13.75,"曼谷|BANGKOK|BKK"),
        new Site(101.7,3.1,"吉隆坡|KUALA LUMPUR|KUL"),new Site(106.8,-6.2,"雅加达|JAKARTA"),
        new Site(120.98,14.6,"马尼拉|MANILA"),new Site(106.7,10.8,"胡志明|HO CHI MINH"),
        new Site(72.9,19.1,"孟买|MUMBAI|BOM"),new Site(55.27,25.2,"迪拜|DUBAI|DXB"),
        new Site(-118.24,34.05,"洛杉矶|洛杉磯|LOS ANGELES|LAX|LA"),new Site(-121.89,37.34,"圣何塞|聖何塞|SAN JOSE|SJC"),
        new Site(-122.4,37.78,"旧金山|三藩市|SAN FRANCISCO|SFO"),new Site(-122.33,47.61,"西雅图|SEATTLE|SEA"),
        new Site(-74,40.7,"纽约|紐約|NEW YORK|NYC|JFK"),new Site(-87.6,41.9,"芝加哥|CHICAGO|ORD"),
        new Site(-96.8,32.8,"达拉斯|DALLAS|DFW"),new Site(-80.2,25.8,"迈阿密|MIAMI"),
        new Site(-123.12,49.28,"温哥华|VANCOUVER|YVR"),new Site(-79.38,43.65,"多伦多|TORONTO|YYZ"),
        new Site(-0.13,51.51,"伦敦|倫敦|LONDON|LHR"),new Site(2.35,48.85,"巴黎|PARIS|CDG"),
        new Site(8.68,50.1,"法兰克福|法蘭克福|FRANKFURT|FRA"),new Site(4.9,52.37,"阿姆斯特丹|AMSTERDAM|AMS"),
        new Site(8.54,47.37,"苏黎世|ZURICH"),new Site(18.07,59.33,"斯德哥尔摩|STOCKHOLM"),
        new Site(37.62,55.75,"莫斯科|MOSCOW"),new Site(28.97,41,"伊斯坦布尔|ISTANBUL"),
        new Site(151.21,-33.87,"悉尼|雪梨|SYDNEY|SYD"),new Site(144.96,-37.8,"墨尔本|MELBOURNE"),
        new Site(-46.63,-23.55,"圣保罗|SAO PAULO|SÃO PAULO"),new Site(28,-26.2,"约翰内斯堡|JOHANNESBURG"),
        new Site(138,36,"日本|JAPAN|JP|JPN|🇯🇵"),new Site(121,23.6,"台湾|台灣|TAIWAN|TW|🇹🇼"),
        new Site(128,36,"韩国|韓國|KOREA|KR|🇰🇷"),new Site(101,15,"泰国|THAILAND|TH|🇹🇭"),
        new Site(102,4,"马来西亚|馬來西亞|MALAYSIA|MY|🇲🇾"),new Site(117,-2,"印尼|印度尼西亚|INDONESIA|ID|🇮🇩"),
        new Site(122,12,"菲律宾|PHILIPPINES|PH|🇵🇭"),new Site(107,16,"越南|VIETNAM|VN|🇻🇳"),
        new Site(79,22,"印度|INDIA|IN|🇮🇳"),new Site(55,24,"阿联酋|UAE|AE|🇦🇪"),
        new Site(-99,39,"美国|美國|UNITED STATES|USA|US|🇺🇸"),new Site(-108,56,"加拿大|CANADA|CA|🇨🇦"),
        new Site(-102,23,"墨西哥|MEXICO|MX|🇲🇽"),new Site(-52,-12,"巴西|BRAZIL|BR|🇧🇷"),
        new Site(-64,-34,"阿根廷|ARGENTINA|AR|🇦🇷"),new Site(-3,54,"英国|英國|BRITAIN|UNITED KINGDOM|UK|GB|🇬🇧"),
        new Site(10,51,"德国|德國|GERMANY|DE|🇩🇪"),new Site(2,47,"法国|法國|FRANCE|FR|🇫🇷"),
        new Site(5.4,52,"荷兰|荷蘭|NETHERLANDS|NL|🇳🇱"),new Site(8.3,46.8,"瑞士|SWITZERLAND|CH|🇨🇭"),
        new Site(12.6,42,"意大利|ITALY|IT|🇮🇹"),new Site(-4,40,"西班牙|SPAIN|ES|🇪🇸"),
        new Site(19,52,"波兰|POLAND|PL|🇵🇱"),new Site(15,62,"瑞典|SWEDEN|SE|🇸🇪"),
        new Site(26,64,"芬兰|FINLAND|FI|🇫🇮"),new Site(15,66,"挪威|NORWAY|NO|🇳🇴"),
        new Site(35,39,"土耳其|TURKEY|TR|🇹🇷"),new Site(90,60,"俄罗斯|俄羅斯|RUSSIA|RU|🇷🇺"),
        new Site(134,-25,"澳大利亚|澳洲|AUSTRALIA|AU|🇦🇺"),new Site(174,-41,"新西兰|NEW ZEALAND|NZ|🇳🇿"),
        new Site(24,-30,"南非|SOUTH AFRICA|ZA|🇿🇦"),new Site(31,27,"埃及|EGYPT|EG|🇪🇬")
    };
    internal static Site Lookup(string name){
        if(String.IsNullOrWhiteSpace(name))return null;
        var t=name.ToUpperInvariant();
        if(t.Contains("://")||t.Contains("TOKEN=")||t.Contains("PASSWORD="))return null;
        foreach(var site in sites)if(site.Matches(t))return site;
        return null;
    }
 }

 internal sealed class MapPin {
    public readonly AtlasGeography.Site Site;
    public string Title,Detail;
    public int Count;
    public bool Selected;
    public MapPin(AtlasGeography.Site site){Site=site;}
 }

 internal sealed class WorldMap {
    readonly Canvas panel;
    readonly Action<string> choose;
    readonly Dictionary<string,AtlasGeography.Site> cache=new Dictionary<string,AtlasGeography.Site>();
    readonly List<Rect> occupied=new List<Rect>();
    List<MapPin> pins=new List<MapPin>();
    bool active,live,verified,enabled,dragging,manual;
    Point? exit,origin,previous;
    string originName,previousName;
    string exitName,signature;
    Point center,drag;
    double scale;
    double W {get{return panel.ActualWidth;}}
    double H {get{return panel.ActualHeight;}}
    bool dark;
    public void SetDark(bool value){
        dark=value;
        if(W>0&&H>0)Draw();
    }
    Brush Ink(string color){
        if(dark)switch(color){
            case "#F9FBFF":color="#253F5D";break;
            case "#A4C5E9":color="#467095";break;
            case "#CDE4FF":color="#213952";break;
            case "#DDEDFE":color="#1C314A";break;
            case "#B7D1EF":color="#355473";break;
            case "#6689B7":color="#97B0CC";break;
            case "#31598B":color="#A1C2EA";break;
            case "#2563EB":color="#7FAFFF";break;
        }
        var brush=(SolidColorBrush)new BrushConverter().ConvertFromString(color);brush.Freeze();return brush;
    }
    public AtlasGeography.Site Lookup(string name){
        if(String.IsNullOrEmpty(name))return null;
        AtlasGeography.Site site;
        if(!cache.TryGetValue(name,out site)){
            if(cache.Count>8192)cache.Clear();
            cache[name]=site=AtlasGeography.Lookup(name);
        }
        return site;
    }
    public WorldMap(Canvas canvas,Action<string> onPick){
        panel=canvas; choose=onPick;
        panel.SizeChanged+=(s,e)=>{if(manual)Draw();else Fit();};
        panel.MouseWheel+=(s,e)=>{ZoomAt(e.GetPosition(panel),e.Delta>0?1.24:1/1.24);e.Handled=true;};
        panel.MouseLeftButtonDown+=(s,e)=>{
            if(e.Handled)return;
            drag=e.GetPosition(panel);
            if(e.ClickCount==2){ZoomAt(drag,1.8);e.Handled=true;return;}
            dragging=panel.CaptureMouse();panel.Cursor=Cursors.SizeAll;
        };
        panel.MouseMove+=(s,e)=>{
            if(!dragging||scale<=0)return;
            Point next=e.GetPosition(panel);
            Shift(next.X-drag.X,next.Y-drag.Y);drag=next;
        };
        panel.LostMouseCapture+=(s,e)=>{dragging=false;panel.Cursor=null;};
        panel.MouseLeftButtonUp+=(s,e)=>{if(dragging)panel.ReleaseMouseCapture();};
        panel.IsVisibleChanged+=(s,e)=>{Draw();};
    }
    public void Update(List<MapPin> points,bool online,bool sampling,Point? location,bool confirmed,string caption,bool clickable,
                       Point? from=null,string fromName="",Point? prior=null,string priorName=""){
        string next=String.Join("|",online,sampling,location,confirmed,caption,clickable,from,fromName,prior,priorName,
            String.Join("\n",points.Select(p=>String.Join("\t",p.Site.Name,p.Title,p.Detail,p.Selected))));
        if(signature==next)return;
        bool viewChanged=live!=sampling;
        bool changed=origin!=from||previous!=prior||exit!=location||live!=sampling||!pins.Select(p=>p.Site).SequenceEqual(points.Select(p=>p.Site));
        signature=next;pins=points;active=online;live=sampling;exit=location;
        verified=confirmed&&location.HasValue;exitName=caption;enabled=clickable;
        origin=from;originName=fromName;previous=prior;previousName=priorName;
        if((changed&&(!manual||!live||viewChanged))||scale==0)Fit();else Draw();
    }
    static double Wrap(double n){return n-360*Math.Floor((n+180)/360);}
    static double Clamp(double n,double lo,double hi){return Math.Min(hi,Math.Max(lo,n));}
    public void Fit(){
        manual=false;
        if(W<40||H<40)return;
        var pts=pins.Select(p=>p.Site.Position).ToList();
        if(exit.HasValue)pts.Add(exit.Value);
        if(origin.HasValue)pts.Add(origin.Value);
        if(previous.HasValue)pts.Add(previous.Value);
        center=new Point(40,16);scale=W/365;
        if(pts.Count>0){
            // Cut at the largest empty longitude interval so Tokyo–California crosses the Pacific.
            var lng=pts.Select(p=>p.X).OrderBy(n=>n).ToArray();
            double gap=-1,start=0;
            for(int i=0;i<lng.Length;i++){
                double b=i+1<lng.Length?lng[i+1]:lng[0]+360;
                if(b-lng[i]>gap){gap=b-lng[i];start=b;}
            }
            double min=pts.Min(p=>p.Y),max=pts.Max(p=>p.Y);
            center=new Point(Wrap(start+(360-gap)*.5),(min+max)*.5);
            scale=Math.Max(W/370,Math.Min((W-130)/Math.Max(35,360-gap),(H-100)/Math.Max(36,max-min)));
            center.X=Wrap(center.X-10/scale);
        }
        Draw();
    }
    Point Map(Point geo){return new Point(W*.5+Wrap(geo.X-center.X)*scale,H*.5+(center.Y-geo.Y)*scale);}
    public void Zoom(double factor){ZoomAt(new Point(W*.5,H*.5),factor);}
    void ZoomAt(Point anchor,double factor){
        if(scale<=0||W<40)return;
        double prev=scale;
        scale=Clamp(scale*factor,W/370,240);
        center.X=Wrap(center.X+(anchor.X-W*.5)*(1/prev-1/scale));
        center.Y=Clamp(center.Y-(anchor.Y-H*.5)*(1/prev-1/scale),-85,85);
        manual=true;Draw();
    }
    void Shift(double x,double y){
        manual=true;center.X=Wrap(center.X-x/scale);
        center.Y=Clamp(center.Y+y/scale,-85,85);Draw();
    }
    void Put(UIElement el,double x,double y,bool hit=false){
        Canvas.SetLeft(el,x);Canvas.SetTop(el,y);el.IsHitTestVisible=hit;panel.Children.Add(el);
    }
    void Text(string text,double x,double y){
        Put(new TextBlock{Text=text,FontFamily=new FontFamily("Consolas"),FontSize=10,Foreground=Ink("#6689B7")},x,y);
    }
    void Background(){
        var g=new StreamGeometry{FillRule=FillRule.Nonzero};
        using(var ctx=g.Open()){
            foreach(var outline in AtlasGeography.Land)for(int i=-1;i<=1;i++){
                double x=W*.5+(360*i-center.X)*scale;
                if(x+outline.Min(p=>p.X)*scale>W+12||x+outline.Max(p=>p.X)*scale< -12)continue;
                bool first=true;
                foreach(var geo in outline){
                    var pt=new Point(x+geo.X*scale,H*.5+(center.Y-geo.Y)*scale);
                    if(first){ctx.BeginFigure(pt,true,true);first=false;}else ctx.LineTo(pt,true,true);
                }
            }
        }
        g.Freeze();
        foreach(int d in new[]{19,10,1})Put(new Path{Data=g,Fill=d==1?Ink("#F9FBFF"):null,
            Stroke=Ink(d==1?"#A4C5E9":d==10?"#CDE4FF":"#DDEDFE"),StrokeLineJoin=PenLineJoin.Round,StrokeThickness=d},0,0);
        double step=new double[]{.25,.5,1,2,5,10,15,30,45,60,90}.FirstOrDefault(n=>n*scale>=62);
        if(step==0)step=90;
        var grid=new StreamGeometry();
        using(var ctx=grid.Open()){
            for(double n=-180;n<180;n+=step){
                double x=Map(new Point(n,0)).X;
                if(x<1||x>W)continue;
                ctx.BeginFigure(new Point(x,0),false,false);ctx.LineTo(new Point(x,H),true,false);
                if(x<W-39)Text(Math.Abs(n)+"°"+(n==0?"":n>0?"E":"W"),x+3,H-16);
            }
            for(double n=-90;n<=90;n+=step){
                double y=Map(new Point(0,n)).Y;
                if(y<0||y>H)continue;
                ctx.BeginFigure(new Point(0,y),false,false);ctx.LineTo(new Point(W,y),true,false);
                if(y>17&&y<H-22)Text(Math.Abs(n)+"°"+(n==0?"":n>0?"N":"S"),5,y-14);
            }
        }
        Put(new Path{Data=grid,Stroke=Ink("#B7D1EF"),StrokeThickness=.8,StrokeDashArray=new DoubleCollection{3,4}},0,0);
        Text("N",W-23,7);
        Put(new Path{Data=Geometry.Parse("M0 16 L5 0 10 16 5 12Z"),Fill=Ink("#31598B")},W-25,20);
    }
    void Link(Point a,Point b,string color,bool dashed,bool animate){
        double length=(a-b).Length;
        if(length<4)return;
        var middle=new Point((a.X+b.X)/2,Math.Max(6,(a.Y+b.Y)/2-Math.Min(94,length*.42)));
        if(Math.Abs(a.X-b.X)<45)middle.X-=length*.24;
        var fig=new PathFigure{StartPoint=a,IsClosed=false};
        fig.Segments.Add(new QuadraticBezierSegment(middle,b,true));
        var geometry=new PathGeometry(new[]{fig});
        var arc=new Path{Tag=dashed?"candidate":"route",Data=geometry,Stroke=Ink(color),StrokeThickness=dashed?1.25:2.5};
        if(dashed)arc.StrokeDashArray=new DoubleCollection{3,4};
        Put(arc,0,0);
        if(!animate||!panel.IsVisible||!SystemParameters.ClientAreaAnimation)return;
        var light=new Ellipse{Height=7,Width=7,Fill=Brushes.White,Stroke=Ink(color),StrokeThickness=1.5};
        Put(light,-3.5,-3.5);
        var transform=new TranslateTransform();light.RenderTransform=transform;
        foreach(bool x in new[]{true,false})transform.BeginAnimation(x?TranslateTransform.XProperty:TranslateTransform.YProperty,
            new DoubleAnimationUsingPath{PathGeometry=geometry,Source=x?PathAnimationSource.X:PathAnimationSource.Y,
                Duration=TimeSpan.FromSeconds(3),RepeatBehavior=RepeatBehavior.Forever});
    }
    void Dot(Point point,string color,bool diamond=false){
        Put(new Ellipse{Width=22,Height=22,Opacity=.17,Fill=Ink(color)},point.X-11,point.Y-11);
        Put(new Border{Width=12,Height=12,Background=Ink(color),BorderBrush=Brushes.White,BorderThickness=new Thickness(2),
            CornerRadius=new CornerRadius(diamond?2:6),RenderTransformOrigin=new Point(.5,.5),RenderTransform=new RotateTransform(diamond?45:0)},point.X-6,point.Y-6);
    }
    Rect LabelSpot(Point p,double width,double height){
        foreach(double dy in new[]{-height*.5,-height-7,7,-height*1.6,height*.6})
            foreach(double dx in new[]{12,-width-12,-width*.5}){
                var r=new Rect(p.X+dx,p.Y+dy,width,height);
                if(r.Left<5||r.Top<4||r.Right>W-5||r.Bottom>H-14||r.Contains(p))continue;
                if(occupied.Any(o=>o.IntersectsWith(r)))continue;
                occupied.Add(Rect.Inflate(r,2,3));return r;
            }
        return Rect.Empty;
    }
    void Badge(Point pt,string title,string detail,string fill,string ink,string tag,Action action,bool priority){
        var stack=new StackPanel{VerticalAlignment=VerticalAlignment.Center};
        stack.Children.Add(new TextBlock{Text=title,FontSize=12,FontWeight=FontWeights.SemiBold,TextTrimming=TextTrimming.CharacterEllipsis});
        stack.Children.Add(new TextBlock{Text=detail,FontSize=10,Opacity=.89,TextTrimming=TextTrimming.CharacterEllipsis});
        stack.Measure(new Size(160,60));
        double width=Clamp(Math.Ceiling(stack.DesiredSize.Width)+22,72,Math.Min(133,W*.35));
        Rect spot=LabelSpot(pt,width,44);
        if(spot.IsEmpty&&priority)spot=LabelSpot(pt,72,44);
        bool tiny=spot.IsEmpty;
        if(tiny&&action==null)return;
        if(tiny)spot=new Rect(pt.X-9,pt.Y-9,18,18);
        var btn=new Button{Tag=tag,Style=(Style)panel.FindResource("Weak"),Width=spot.Width,Height=spot.Height,
            Padding=new Thickness(tiny?0:8,0,tiny?0:8,0),Background=tiny?Brushes.Transparent:Ink(fill),Foreground=Ink(ink),
            BorderThickness=new Thickness(0),ToolTip=title+" · "+detail,Content=tiny?null:stack,IsEnabled=enabled};
        System.Windows.Automation.AutomationProperties.SetName(btn,title+" "+detail);
        if(action!=null)btn.Click+=(s,e)=>action();
        if(!tiny&&(Math.Abs(spot.Top+22-pt.Y)>25)){
            Put(new Line{X1=pt.X,Y1=pt.Y,X2=spot.Left+spot.Width/2,Y2=spot.Top+22,Stroke=Ink("#94AACD")},0,0);
        }
        Put(btn,spot.Left,spot.Top,action!=null);
    }
    void Draw(){
        if(scale<=0||W<100||H<90)return;
        panel.Children.Clear();occupied.Clear();Background();
        occupied.Add(new Rect(W-41,H-103,41,103));occupied.Add(new Rect(W-37,0,37,40));
        Point start=origin.HasValue?Map(origin.Value):new Point(58,H*.52);
        Point? finish=verified?(Point?)Map(exit.Value):null;
        var visible=pins.Where(p=>new Rect(0,0,W,H).Contains(Map(p.Site.Position))).OrderByDescending(p=>p.Selected).ToList();
        bool showStart=active&&(live?visible.Count>0:pins.Any(p=>p.Selected));
        if(showStart&&!origin.HasValue)occupied.Add(new Rect(4,start.Y-15,62,30));
        if(origin.HasValue)occupied.Add(new Rect(start-new Vector(6,6),new Size(12,12)));
        if(exit.HasValue)occupied.Add(new Rect(Map(exit.Value)-new Vector(6,6),new Size(12,12)));
        foreach(var p in visible)occupied.Add(new Rect(Map(p.Site.Position)-new Vector(6,6),new Size(12,12)));
        int movement=0;
        if(showStart){
            foreach(var p in visible.Where(p=>!p.Selected).Take(6))Link(start,Map(p.Site.Position),"#8DAFD8",true,false);
            foreach(var p in visible.Where(p=>p.Selected)){
                Point pos=Map(p.Site.Position);
                Link(start,pos,"#2563EB",false,movement++<4);
                if(finish.HasValue&&new Rect(0,0,W,H).Contains(finish.Value))
                    Link(pos,finish.Value,"#059C87",false,movement++<6);
            }
            if(!origin.HasValue){
                Put(new Border{CornerRadius=new CornerRadius(7),Background=Ink("#112F6D"),Padding=new Thickness(9,4,9,4),
                    Child=new TextBlock{Text="本机",FontSize=12,Foreground=Brushes.White}},7,start.Y-12);
                Dot(start,"#112F6D");
            }
        }
        if(origin.HasValue&&new Rect(0,0,W,H).Contains(start)){
            Dot(start,"#112F6D");
            Badge(start,"连接前",originName,"#112F6D","#FFFFFF","origin",null,true);
        }
        if(exit.HasValue&&new Rect(0,0,W,H).Contains(Map(exit.Value))){
            Point at=Map(exit.Value);
            Dot(at,"#048872",true);
            Badge(at,verified?"◆ 住宅出口":"◆ 查询出口",String.IsNullOrEmpty(exitName)?"IPinfo":exitName,"#087C70","#FFFFFF","exit",null,true);
        }
        if(previous.HasValue&&previous!=origin&&previous!=exit&&new Rect(0,0,W,H).Contains(Map(previous.Value))){
            var prior=Map(previous.Value);
            Dot(prior,"#A35806");
            Badge(prior,"切换前",previousName,"#935015","#FFFFFF","previous",null,false);
        }
        foreach(var p in visible){
            Point at=Map(p.Site.Position);
            Dot(at,p.Selected?"#2360E6":"#628BC6");
            string tag=p.Site.Name;
            if(!live&&enabled){
                var target=new Border{Width=18,Height=18,Background=Brushes.Transparent,Cursor=Cursors.Hand,ToolTip=p.Title+" · "+p.Detail};
                target.MouseLeftButtonDown+=(s,e)=>{e.Handled=true;choose(tag);};
                Put(target,at.X-9,at.Y-9,true);
            }
            Badge(at,p.Title,p.Detail,p.Selected?"#194DB7":"#FFFFFF",p.Selected?"#FFFFFF":"#183C75",
                tag,live?null:(Action)(()=>choose(tag)),p.Selected);
        }
    }
 }
}
