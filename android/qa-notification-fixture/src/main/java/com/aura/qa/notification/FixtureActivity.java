package com.aura.qa.notification;

import android.app.*;
import android.content.Intent;
import android.os.Bundle;
import android.widget.TextView;

/** Synthetic data only; no network permission, contacts or messaging SDK. */
public final class FixtureActivity extends Activity {
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        TextView label=new TextView(this);label.setText("Aura QA fixture: synthetic notification only");setContentView(label);
        getSharedPreferences("result",0).edit().clear().commit();
        NotificationManager manager=getSystemService(NotificationManager.class);
        manager.createNotificationChannel(new NotificationChannel("qa","Aura QA fixture",NotificationManager.IMPORTANCE_DEFAULT));
        PendingIntent receiver=PendingIntent.getBroadcast(this,1,new Intent(this,ReplyReceiver.class),PendingIntent.FLAG_MUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
        RemoteInput input=new RemoteInput.Builder("qa_reply").setLabel("Synthetic reply").build();
        Notification.Action action=new Notification.Action.Builder(null,"Reply",receiver).addRemoteInput(input).build();
        manager.notify(71,new Notification.Builder(this,"qa").setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("Aura QA Alice").setContentText("Synthetic fixture message").addAction(action).build());
    }
}
