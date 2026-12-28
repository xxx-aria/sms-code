package io.github.xxxaria.otpbridge.sms

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.provider.Telephony
import io.github.xxxaria.otpbridge.OtpApp
import io.github.xxxaria.otpbridge.core.CodeDetector
import io.github.xxxaria.otpbridge.notify.CodeListener
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull

/**
 * Woken by Android for every incoming SMS, even when the app is closed. Looks for a
 * code in the text and sends only that code (labelled "SMS") to the paired laptops.
 * The message text is never stored, logged or sent.
 */
class SmsReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Telephony.Sms.Intents.SMS_RECEIVED_ACTION) return
        val app = context.applicationContext as OtpApp
        if (!app.store.active || !app.store.smsEnabled) return
        val parts = Telephony.Sms.Intents.getMessagesFromIntent(intent) ?: return
        val codes = parts.groupBy { it.originatingAddress }
            .values
            .mapNotNull { message -> CodeDetector.find(message.joinToString("") { it.messageBody.orEmpty() }) }
            .distinct()
        if (codes.isEmpty()) return

        val pending = goAsync()
        app.scope.launch {
            try {
                withTimeoutOrNull(9_000) {
                    for (code in codes) {
                        val outcomes = app.delivery.deliver(code, "SMS")
                        if (app.store.dismissAfterSend && outcomes.any { it.ok }) {
                            CodeListener.dismissSmsNotification(code)
                        }
                    }
                }
            } finally {
                pending.finish()
            }
        }
    }
}
