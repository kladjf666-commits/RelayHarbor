package io.relayharbor.app;

import android.content.*;
import android.database.*;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;
import java.io.*;

/** Only the verified, current APK can be read via a temporary URI grant. */
public final class UpdateProvider extends ContentProvider {
    static final String TYPE="application/vnd.android.package-archive";
    static Uri uri(File file){return Uri.parse("content://io.relayharbor.app.updates/"+file.getName());}
    @Override public boolean onCreate(){return true;}
    private File resolve(Uri requested){
        Context ctx=getContext();
        File apk=UpdateDownload.ready(ctx,AppUpdates.available(ctx));
        return apk!=null&&uri(apk).equals(requested)?apk:null;
    }
    @Override public String getType(Uri uri){return resolve(uri)==null?null:TYPE;}
    @Override public ParcelFileDescriptor openFile(Uri uri,String mode)throws FileNotFoundException{
        File apk=resolve(uri);
        if(apk==null||!"r".equals(mode))throw new FileNotFoundException();
        return ParcelFileDescriptor.open(apk,ParcelFileDescriptor.MODE_READ_ONLY);
    }
    @Override public Cursor query(Uri uri,String[] columns,String selection,String[] args,String order){
        File apk=resolve(uri);
        if(apk==null)return null;
        if(columns==null)columns=new String[]{OpenableColumns.DISPLAY_NAME,OpenableColumns.SIZE};
        MatrixCursor cursor=new MatrixCursor(columns);
        MatrixCursor.RowBuilder row=cursor.newRow();
        for(String column:columns){
            if(OpenableColumns.DISPLAY_NAME.equals(column))row.add("RelayHarbor.apk");
            else if(OpenableColumns.SIZE.equals(column))row.add(apk.length());
            else row.add(null);
        }
        return cursor;
    }
    @Override public int delete(Uri u,String s,String[] a){throw new UnsupportedOperationException();}
    @Override public int update(Uri u,ContentValues v,String s,String[] a){throw new UnsupportedOperationException();}
    @Override public Uri insert(Uri u,ContentValues v){throw new UnsupportedOperationException();}
}
