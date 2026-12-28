package io.github.xxxaria.otpbridge.notify

import android.app.Notification
import android.content.res.Resources
import androidx.core.app.NotificationCompat

/** The readable texts of a notification, most specific first (latest chat message, big text, text, lines). */
fun notificationTexts(notification: Notification): List<String> {
    val extras = notification.extras
    val title = extras.getCharSequence(Notification.EXTRA_TITLE)?.toString().orEmpty()
    val bodies = mutableListOf<String>()

    NotificationCompat.MessagingStyle.extractMessagingStyleFromNotification(notification)
        ?.messages?.lastOrNull()?.text?.toString()?.let { bodies += it }
    extras.getCharSequence(Notification.EXTRA_BIG_TEXT)?.toString()?.let { bodies += it }
    extras.getCharSequence(Notification.EXTRA_TEXT)?.toString()?.let { bodies += it }
    extras.getCharSequenceArray(Notification.EXTRA_TEXT_LINES)?.lastOrNull()?.toString()?.let { bodies += it }

    // The title often carries the keyword ("Your code") or the sender; keep it with each body.
    return bodies.filter { it.isNotBlank() }.distinct().map { if (title.isBlank()) it else "$title\n$it" }
}

/**
 * Android 15+ replaces the text of notifications that contain a code with a fixed system
 * message for apps without the RECEIVE_SENSITIVE_NOTIFICATIONS app-op (granted via adb).
 */
object Redaction {
    private val systemMessage: String? by lazy {
        val res = Resources.getSystem()
        val id = res.getIdentifier("redacted_notification_message", "string", "android")
        if (id != 0) runCatching { res.getString(id) }.getOrNull() else null
    }

    fun isRedacted(notification: Notification): Boolean {
        val text = notification.extras.getCharSequence(Notification.EXTRA_TEXT)?.toString()?.trim() ?: return false
        return text == systemMessage || text.equals("Sensitive notification content hidden", ignoreCase = true)
    }
}
