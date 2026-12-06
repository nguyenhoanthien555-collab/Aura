package com.aura.qa.notification;

import android.app.RemoteInput;
import android.content.*;
import android.os.Bundle;

public final class ReplyReceiver extends BroadcastReceiver {
    @Override public void onReceive(Context context,Intent intent) {
        Bundle results=RemoteInput.getResultsFromIntent(intent);
        if(results==null)return;
        android.content.SharedPreferences prefs=context.getSharedPreferences("result",0);
        prefs.edit().putString("reply",String.valueOf(results.getCharSequence("qa_reply")))
            .putInt("count",prefs.getInt("count",0)+1).commit();
    }
}
