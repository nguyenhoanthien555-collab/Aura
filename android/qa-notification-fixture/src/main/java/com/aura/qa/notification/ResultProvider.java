package com.aura.qa.notification;

import android.content.*;
import android.database.Cursor;
import android.net.Uri;
import android.os.Bundle;

/** Read-only observation of synthetic fixture output for instrumentation. */
public final class ResultProvider extends ContentProvider {
    public boolean onCreate(){return true;}
    public Bundle call(String method,String argument,Bundle extras){
        android.content.SharedPreferences prefs=getContext().getSharedPreferences("result",0);
        Bundle result=new Bundle();result.putInt("count",prefs.getInt("count",0));result.putString("reply",prefs.getString("reply",""));return result;
    }
    public Cursor query(Uri u,String[] p,String s,String[] a,String o){return null;}
    public String getType(Uri u){return null;}
    public Uri insert(Uri u,ContentValues v){throw new UnsupportedOperationException();}
    public int delete(Uri u,String s,String[] a){throw new UnsupportedOperationException();}
    public int update(Uri u,ContentValues v,String s,String[] a){throw new UnsupportedOperationException();}
}
