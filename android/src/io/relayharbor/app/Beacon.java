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
    // Generalized coastlines from windows/WorldMap.cs, drawn locally without tiles.
    static final class Atlas extends View {
        static final float[][] LAND={
            {-168f,66f,-163f,70f,-150f,71f,-137f,69f,-128f,70f,-121f,69f,-115f,68f,-108f,67f,-99f,68f,-94f,64f,-89f,69f,-83f,67f,-87f,62f,-94f,60f,-95f,57f,-89f,56f,-82f,52f,-79f,55f,-77f,60f,-78f,63f,-70f,61f,-64f,59f,-60f,54f,-56f,51f,-64f,50f,-69f,47f,-60f,46f,-66f,44f,-71f,42f,-74f,40f,-76f,35f,-81f,31f,-80f,26f,-82f,25f,-84f,30f,-90f,29f,-94f,30f,-97f,26f,-97f,21f,-94f,18f,-91f,19f,-90f,22f,-87f,21f,-89f,16f,-85f,16f,-83f,13f,-82f,9f,-78f,9f,-77f,7f,-83f,8f,-87f,12f,-93f,15f,-102f,18f,-106f,22f,-109f,27f,-114f,31f,-110f,23f,-114f,26f,-117f,32f,-122f,37f,-125f,43f,-124f,48f,-129f,53f,-133f,56f,-141f,60f,-149f,61f,-152f,58f,-162f,55f,-169f,54f,-158f,58f,-166f,60f,-161f,64f,-168f,65f},
            {-81f,8f,-73f,12f,-64f,10f,-60f,8f,-51f,4f,-50f,0f,-44f,-2f,-35f,-6f,-39f,-15f,-41f,-21f,-47f,-24f,-52f,-32f,-58f,-38f,-64f,-41f,-66f,-48f,-69f,-52f,-65f,-55f,-73f,-54f,-76f,-47f,-73f,-38f,-71f,-30f,-70f,-19f,-76f,-14f,-81f,-5f,-80f,0f,-77f,4f},
            {-73f,78f,-66f,82f,-44f,84f,-22f,82f,-12f,76f,-20f,70f,-24f,66f,-44f,60f,-52f,64f,-56f,72f,-65f,76f},
            {-82f,73f,-71f,73f,-62f,69f,-66f,66f,-63f,63f,-69f,63f,-76f,68f,-82f,69f},
            {-119f,76f,-110f,78f,-100f,74f,-105f,70f,-116f,71f},
            {-94f,81f,-80f,83f,-71f,80f,-86f,75f},
            {-84f,22f,-79f,23f,-74f,20f,-79f,20f},
            {-75f,19f,-69f,20f,-68f,18f,-73f,18f},
            {-17f,15f,-16f,24f,-10f,30f,-6f,36f,5f,37f,10f,37f,12f,33f,20f,32f,24f,32f,32f,31f,35f,26f,38f,20f,43f,12f,51f,12f,49f,6f,44f,0f,40f,-6f,40f,-14f,35f,-20f,36f,-25f,31f,-30f,26f,-34f,19f,-35f,15f,-29f,12f,-19f,13f,-10f,9f,-4f,9f,3f,5f,5f,-1f,5f,-8f,4f,-15f,10f},
            {44f,-25f,43f,-20f,46f,-16f,50f,-12f,50f,-17f,47f,-24f},
            {-10f,36f,-9f,43f,-2f,43f,-5f,48f,1f,50f,6f,54f,8f,57f,12f,55f,10f,53f,16f,54f,22f,55f,24f,59f,30f,60f,23f,60f,22f,65f,25f,66f,21f,66f,17f,62f,19f,58f,14f,55f,11f,59f,6f,58f,5f,62f,12f,66f,20f,70f,28f,71f,34f,69f,41f,67f,40f,65f,34f,66f,38f,64f,43f,66f,47f,67f,55f,69f,66f,69f,69f,73f,73f,69f,79f,73f,92f,76f,104f,77f,115f,73f,124f,73f,133f,71f,142f,73f,150f,71f,162f,69f,171f,70f,181f,68f,190f,66f,182f,64f,177f,65f,172f,61f,164f,60f,163f,56f,160f,53f,156f,51f,155f,56f,159f,61f,150f,60f,145f,59f,139f,56f,137f,53f,142f,51f,140f,47f,136f,44f,132f,43f,129f,41f,130f,38f,129f,35f,126f,34f,126f,37f,124f,39f,125f,40f,121f,39f,122f,41f,118f,39f,119f,37f,122.6f,37f,120f,35f,121.8f,31.5f,121.3f,29f,119f,25f,116f,23f,114f,22.4f,110.4f,21f,109f,21.5f,106f,20f,107f,17f,109.4f,13f,108f,10.5f,105f,8.6f,104f,10.6f,102.8f,12f,100.5f,13.6f,99.8f,10f,102f,6f,104.3f,1.5f,103.6f,1.2f,101f,3.5f,99f,7f,98f,11f,97.5f,16f,94.5f,16f,92f,21f,89f,22f,86f,20f,81f,16f,80f,10f,77f,8f,75f,13f,73f,19f,69f,22f,67f,24f,61f,25f,56f,27f,52f,28f,48f,30f,51f,25f,55f,25f,57f,23f,60f,22f,58f,18f,51f,16f,45f,13f,43f,14f,40f,21f,35f,28f,34f,32f,36f,36f,31f,36f,26f,37f,27f,40f,33f,42f,39f,41f,42f,42f,37f,45f,30f,46f,28f,43f,24f,40f,23f,37f,21f,38f,19f,41f,14f,45f,13f,44f,16f,41f,18f,40f,16f,38f,12f,42f,9f,44f,4f,43f,1f,41f,-1f,38f,-6f,36f},
            {-8f,50f,-5f,52f,-6f,55f,-6f,58f,-3f,58f,0f,54f,2f,52f,-1f,51f},
            {-11f,52f,-10f,55f,-6f,55f,-6f,52f},
            {-24f,64f,-22f,67f,-15f,67f,-13f,64f},
            {10f,38f,15f,38f,15f,36f},
            {-1f,41f,1f,41f,0f,40f},
            {130f,31f,129.5f,33f,131f,34f,132f,33f,131.5f,31f},
            {131f,34f,133f,35.5f,136f,35.5f,139f,37f,140f,40f,141f,41.5f,142f,39f,141f,35.7f,139f,35f,136f,34f,135f,33.4f,134f,34.5f},
            {132f,33.4f,134f,34f,134.6f,33.5f,132.7f,32.7f},
            {140f,41.6f,140.2f,43f,142f,45.6f,145.7f,44f,144f,42.9f,143f,42f,141f,43f},
            {142f,46f,142f,53f,144f,54f,143.5f,49f,144f,46.8f},
            {120f,22f,120.1f,23.5f,121.5f,25.3f,122f,25f,121.5f,23f,120.8f,21.8f},
            {108.6f,19f,110.6f,20.1f,111f,19f,109.4f,18.1f},
            {119.9f,18.5f,122f,18.4f,122f,15f,124f,13f,121f,13f,120f,14.6f},
            {117f,8f,119.6f,11.8f,120f,10.5f},
            {122f,11f,125f,12f,125f,10f,123f,9f},
            {122f,7f,126f,9.5f,126f,6f,124f,5.5f},
            {109f,1f,112f,2f,116f,7f,119f,7f,117f,3f,118f,0f,116f,-4f,113f,-3f,110f,-3f},
            {95.2f,5.8f,98f,5f,104f,0f,106f,-5.5f,104f,-5.8f,100f,-2f,97f,2f},
            {105f,-6f,108f,-6.2f,111f,-6.7f,114f,-7.6f,114f,-8.6f,109f,-7.8f},
            {115f,-8f,122f,-8f,128f,-9f,123f,-9.4f},
            {119f,-5f,120f,0f,121f,1.5f,125f,1f,121f,0f,123f,-4f,121f,-3f},
            {131f,-1f,135f,-2f,141f,-2f,148f,-6f,151f,-10f,143f,-8f,140f,-8f,137f,-5f,132f,-4f},
            {113f,-22f,115f,-20f,121f,-18f,125f,-14f,129f,-15f,131f,-12f,136f,-12f,139f,-18f,142f,-11f,144f,-14f,146f,-19f,152f,-25f,153f,-29f,151f,-34f,147f,-38f,141f,-38f,137f,-34f,133f,-32f,128f,-31f,122f,-34f,116f,-35f,114f,-30f},
            {144f,-41f,148f,-41f,147f,-44f,145f,-43f},
            {173f,-35f,176f,-37f,178f,-38f,176f,-41f,174f,-40f},
            {173f,-41f,174f,-42f,168f,-47f,166f,-45f},
            {80f,10f,82f,7f,81f,6f,80f,7f},
            {-180f,-72f,-140f,-75f,-90f,-72f,-62f,-63f,-65f,-73f,-25f,-74f,0f,-70f,45f,-67f,100f,-66f,150f,-70f,180f,-72f,180f,-90f,-180f,-90f}
        };
        final RouteMonitor.Location before,after;
        final boolean dark;
        final Paint paint=new Paint(Paint.ANTI_ALIAS_FLAG);
        final Path coast=new Path();
        Atlas(Context ctx,RouteMonitor.Location a,RouteMonitor.Location b,boolean night){
            super(ctx);before=a;after=b;dark=night;
            for(float[] ring:LAND){
                coast.moveTo(180+ring[0],90-ring[1]);
                for(int i=2;i<ring.length;i+=2)coast.lineTo(180+ring[i],90-ring[i+1]);
                coast.close();
            }
            coast.setFillType(Path.FillType.EVEN_ODD);
        }
        @Override protected void onDraw(Canvas c){
            float scale=Math.min(getWidth()/360f,getHeight()/180f);
            c.drawColor(dark?0xff10213a:0xffeaf3ff);
            c.translate(getWidth()/2f-180*scale,getHeight()/2f-90*scale);
            c.scale(scale,scale);
            paint.setColor(dark?0xff35537b:0xffbdd6f6);c.drawPath(coast,paint);
            marker(c,before,dark?0xff94bcff:0xff205bd6,7);
            marker(c,after,dark?0xff64dfc3:0xff087f70,4);
        }
        void marker(Canvas c,RouteMonitor.Location loc,int color,int radius){
            if(loc==null||!loc.located())return;
            paint.setColor(Color.WHITE);c.drawCircle(180+loc.lon,90-loc.lat,radius+1,paint);
            paint.setColor(color);c.drawCircle(180+loc.lon,90-loc.lat,radius,paint);
        }
    }
}
