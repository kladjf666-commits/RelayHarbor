package io.relayharbor.app;


import android.content.Context;
import android.graphics.*;
import android.view.View;

/** Small native illustration, scaled to the right edge of the connection panel. */
final class Beacon extends View {
    private final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);
    Beacon(Context context){super(context);setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);}
    private void shape(Canvas c,int color,float... pts){
        Path path=new Path();path.moveTo(pts[0],pts[1]);
        for(int i=2;i<pts.length;i+=2)path.lineTo(pts[i],pts[i+1]);
        path.close();p.setColor(color);c.drawPath(path,p);
    }
    @Override protected void onDraw(Canvas c){
        float size=Math.min(getWidth()/144f,getHeight()/112f);
        c.translate(getWidth()-144*size,getHeight()-112*size);c.scale(size,size);
        p.setColor(0x16ffffff);c.drawCircle(86,44,42,p);c.drawCircle(86,44,31,p);
        shape(c,0x22fff9da,79,41,0,15,0,54,79,46);
        shape(c,0x413068b2,0,85,40,69,68,75,125,57,147,66,147,92,0,92);
        shape(c,0xff163f88,18,90,57,78,83,78,106,85,122,90);
        shape(c,0x447edbfc,0,90,145,90,145,115,0,115);
        shape(c,0xfff1fcff,79,52,93,52,99,81,73,81);
        shape(c,0xff1f63cf,77,61,95,61,97,70,75,70);
        p.setColor(0xfffbe67d);c.drawRect(79,38,93,48,p);
        p.setColor(0xff132f72);c.drawRect(74,48,98,52,p);c.drawRect(85,23,87,33,p);
        c.drawRect(83,74,89,81,p);
        shape(c,0xffeef9ff,72,38,86,27,100,38);
        p.setColor(0x99d5faff);c.drawRect(54,95,102,96,p);c.drawRect(74,100,115,101,p);
        c.drawRect(33,104,67,105,p);
    }
}
