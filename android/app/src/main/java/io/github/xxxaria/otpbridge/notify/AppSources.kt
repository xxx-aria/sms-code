package io.github.xxxaria.otpbridge.notify

import android.app.AppOpsManager
import android.content.Context
import android.content.Intent
import android.graphics.drawable.Drawable
import android.os.Process
import androidx.core.app.NotificationManagerCompat

data class InstalledApp(val pkg: String, val label: String, val icon: Drawable?)

/** Apps that can be code sources, their names and icons, and the related permission checks. */
object AppSources {
    /** Apps that often deliver codes, shown first when adding a source. */
    val SUGGESTED = listOf(
        "com.viber.voip", "org.telegram.messenger", "com.whatsapp", "org.thoughtcrime.securesms",
        "com.google.android.apps.messaging", "com.samsung.android.messaging", "com.google.android.gm",
        "com.microsoft.office.outlook", "ch.protonmail.android", "com.ftband.mono", "ua.privatbank.ap24",
        "ua.gov.diia.app",
    )

    fun label(context: Context, pkg: String): String = runCatching {
        val pm = context.packageManager
        pm.getApplicationLabel(pm.getApplicationInfo(pkg, 0)).toString()
    }.getOrDefault(pkg).take(40)

    fun icon(context: Context, pkg: String): Drawable? =
        runCatching { context.packageManager.getApplicationIcon(pkg) }.getOrNull()

    /** Apps with a launcher icon (visible thanks to the <queries> entry in the manifest). */
    fun launchable(context: Context): List<InstalledApp> {
        val pm = context.packageManager
        val intent = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        return pm.queryIntentActivities(intent, 0)
            .map { it.activityInfo.packageName }
            .distinct()
            .filter { it != context.packageName }
            .map { InstalledApp(it, label(context, it), null) }
            .sortedBy { it.label.lowercase() }
    }

    /** "Notification access" for OTP Bridge is on. */
    fun canReadNotifications(context: Context): Boolean =
        context.packageName in NotificationManagerCompat.getEnabledListenerPackages(context)

    /**
     * Android shows us codes it would otherwise hide (the RECEIVE_SENSITIVE_NOTIFICATIONS
     * app-op, granted with adb by `otp phone setup`). Null if this Android can't tell.
     */
    fun canSeeHiddenCodes(context: Context): Boolean? = runCatching {
        val ops = context.getSystemService(AppOpsManager::class.java)
        ops.unsafeCheckOpNoThrow("android:receive_sensitive_notifications", Process.myUid(), context.packageName) ==
            AppOpsManager.MODE_ALLOWED
    }.getOrNull()
}
