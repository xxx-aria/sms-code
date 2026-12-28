package io.github.xxxaria.otpbridge.deliver

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import io.github.xxxaria.otpbridge.R
import io.github.xxxaria.otpbridge.ui.MainActivity

/** Quiet notifications when a code could not be delivered. They never contain the code. */
class Notifier(private val context: Context) {
    private val manager = NotificationManagerCompat.from(context)

    init {
        val channel = NotificationChannel(CHANNEL, "Delivery problems", NotificationManager.IMPORTANCE_LOW).apply {
            description = "Shown when a code could not reach a laptop. The code itself is never shown."
        }
        context.getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
    }

    fun deliveryFailed(laptopId: String, laptopName: String, message: String) {
        if (context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) return
        val open = PendingIntent.getActivity(
            context, 0, Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE,
        )
        val notification = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.ic_tile)
            .setContentTitle("Code not delivered to $laptopName")
            .setContentText(message)
            .setStyle(NotificationCompat.BigTextStyle().bigText(message))
            .setContentIntent(open)
            .setAutoCancel(true)
            .setTimeoutAfter(10 * 60 * 1000L)
            .build()
        manager.notify(laptopId.hashCode(), notification)
    }

    fun clearFailure(laptopId: String) = manager.cancel(laptopId.hashCode())

    companion object {
        const val CHANNEL = "delivery"
    }
}
