package io.github.xxxaria.otpbridge.notify

import android.app.Notification
import android.content.ComponentName
import android.content.Context
import android.provider.Telephony
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import io.github.xxxaria.otpbridge.OtpApp
import io.github.xxxaria.otpbridge.core.CodeDetector
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/**
 * Reads notifications of the apps chosen as sources, finds a code and sends only the code
 * and the app name to the laptops. Notification texts are never stored, logged or sent.
 * Optionally removes the notification once a laptop received the code.
 */
class CodeListener : NotificationListenerService() {
    private val app get() = application as OtpApp

    override fun onListenerConnected() {
        instance = this
    }

    override fun onListenerDisconnected() {
        if (instance === this) instance = null
    }

    override fun onNotificationPosted(sbn: StatusBarNotification) {
        val pkg = sbn.packageName
        if (pkg == packageName) return
        val n = sbn.notification
        if (n.flags and Notification.FLAG_GROUP_SUMMARY != 0 || n.flags and Notification.FLAG_ONGOING_EVENT != 0) return
        rememberRecent(pkg)

        val store = app.store
        if (!store.active || pkg !in store.sourceApps) return
        if (System.currentTimeMillis() - sbn.postTime > MAX_AGE_MS) return

        val label = AppSources.label(this, pkg)
        if (Redaction.isRedacted(n)) {
            store.markHidden(label)
            return
        }
        val code = notificationTexts(n).firstNotNullOfOrNull { CodeDetector.find(it) } ?: return

        app.scope.launch {
            val outcomes = app.delivery.deliver(code, label)
            if (store.dismissAfterSend && outcomes.any { it.ok }) {
                runCatching { cancelNotification(sbn.key) }
            }
        }
    }

    /** Remove the SMS app's notification that shows this code (after an SMS was delivered). */
    private fun dismissMatching(code: String): Boolean {
        val smsApp = Telephony.Sms.getDefaultSmsPackage(this)
        val candidates = runCatching { activeNotifications }.getOrNull().orEmpty()
            .filter { it.packageName == smsApp || it.packageName in app.store.sourceApps }
            .filter { it.isClearable }
        var removed = false
        for (sbn in candidates) {
            if (notificationTexts(sbn.notification).any { CodeDetector.textContains(it, code) }) {
                runCatching { cancelNotification(sbn.key) }
                removed = true
            }
        }
        return removed
    }

    companion object {
        private const val MAX_AGE_MS = 120_000L

        @Volatile
        private var instance: CodeListener? = null

        val connected: Boolean get() = instance != null

        private val recent = LinkedHashSet<String>()

        /** Apps that showed a notification recently (package names only, memory only). */
        fun recentPackages(): List<String> = synchronized(recent) { recent.toList().asReversed() }

        private fun rememberRecent(pkg: String) = synchronized(recent) {
            recent.remove(pkg)
            recent.add(pkg)
            while (recent.size > 30) recent.remove(recent.first())
        }

        fun component(context: Context) = ComponentName(context, CodeListener::class.java)

        /** The SMS notification usually appears a moment after the SMS broadcast: retry briefly. */
        suspend fun dismissSmsNotification(code: String) {
            repeat(10) {
                if (instance?.dismissMatching(code) == true) return
                delay(500)
            }
        }
    }
}
