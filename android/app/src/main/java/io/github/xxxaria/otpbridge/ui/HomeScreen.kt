package io.github.xxxaria.otpbridge.ui

import android.Manifest
import android.app.StatusBarManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.drawable.Icon as AndroidIcon
import android.net.Uri
import android.os.Build
import android.os.PowerManager
import android.provider.Settings
import android.text.format.DateUtils
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.BatteryChargingFull
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Dashboard
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Keyboard
import androidx.compose.material.icons.filled.Laptop
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.material.icons.filled.QrCodeScanner
import androidx.compose.material.icons.filled.RadioButtonUnchecked
import androidx.compose.material.icons.filled.Sms
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LargeTopAppBar
import androidx.compose.material3.ListItem
import androidx.compose.material3.ListItemDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.LifecycleResumeEffect
import io.github.xxxaria.otpbridge.BuildConfig
import io.github.xxxaria.otpbridge.OtpApp
import io.github.xxxaria.otpbridge.R
import io.github.xxxaria.otpbridge.data.Laptop
import io.github.xxxaria.otpbridge.notify.AppSources
import io.github.xxxaria.otpbridge.tile.PauseTileService
import kotlinx.coroutines.launch
import java.security.SecureRandom

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun HomeScreen(onPair: (PairMode) -> Unit, onSources: () -> Unit) {
    val context = LocalContext.current
    val app = context.applicationContext as OtpApp
    val version by app.store.version.collectAsState()
    var resumed by remember { mutableIntStateOf(0) }
    LifecycleResumeEffect(Unit) {
        resumed++
        onPauseOrDispose { }
    }
    val snackbar = remember { SnackbarHostState() }
    val scope = rememberCoroutineScope()
    var choosePair by remember { mutableStateOf(false) }
    var toRemove by remember { mutableStateOf<Laptop?>(null) }

    // Read fresh on every change and every return to the app (permissions may have changed).
    val laptops = remember(version, resumed) { app.store.laptops().sortedBy { it.pairedAt } }
    val active = remember(version, resumed) { app.store.active }
    val sourceNames = remember(version, resumed) {
        (if (app.store.smsEnabled) listOf("SMS") else emptyList()) +
            app.store.sourceApps.map { AppSources.label(context, it) }.sorted()
    }
    val readAccess = remember(version, resumed) { AppSources.canReadNotifications(context) }
    val seeHidden = remember(version, resumed) { AppSources.canSeeHiddenCodes(context) }
    if (seeHidden == true && app.store.hiddenSeen != null) app.store.clearHidden()
    val sourcesProblem = app.store.sourceApps.isNotEmpty() && (!readAccess || seeHidden == false)

    Scaffold(
        topBar = { LargeTopAppBar(title = { Text(context.getString(R.string.app_name)) }) },
        snackbarHost = { SnackbarHost(snackbar) },
    ) { padding ->
        Column(
            Modifier.padding(padding).verticalScroll(rememberScrollState()).padding(horizontal = 16.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            StatusCard(active, sourceNames) {
                app.store.active = it
                PauseTileService.requestRefresh(context)
            }

            Section("Code sources") {
                ListItem(
                    colors = ListItemDefaults.colors(containerColor = androidx.compose.ui.graphics.Color.Transparent),
                    leadingContent = {
                        Icon(if (sourcesProblem) Icons.Filled.Warning else Icons.Filled.Sms, null,
                            tint = if (sourcesProblem) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.primary)
                    },
                    headlineContent = { Text(sourceNames.joinToString(", ").ifEmpty { "None: nothing is sent" }) },
                    supportingContent = {
                        Text(if (sourcesProblem) "Needs attention: notification access or hidden codes"
                             else "Choose SMS and the apps that send you codes")
                    },
                    trailingContent = { TextButton(onClick = onSources) { Text("Manage") } },
                )
            }

            Section("Laptops") {
                if (laptops.isEmpty()) {
                    Text("Not paired yet. On the laptop run  otp pair, then tap below.",
                        style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(16.dp))
                }
                laptops.forEachIndexed { i, l ->
                    if (i > 0) HorizontalDivider()
                    LaptopRow(l) { toRemove = l }
                }
                Row(Modifier.padding(16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    FilledTonalButton(onClick = { choosePair = true }) { Text("Pair a laptop") }
                    if (laptops.isNotEmpty()) {
                        OutlinedButton(onClick = {
                            scope.launch {
                                val code = "%06d".format(SecureRandom().nextInt(1_000_000))
                                val results = app.delivery.deliver(code, "Test", skipDuplicates = false)
                                val text = results.joinToString("\n") { (if (it.ok) "✓ " else "✗ ") + "${it.laptopName}: ${it.message}" }
                                snackbar.showSnackbar(text.ifEmpty { "No laptop paired." })
                            }
                        }) { Text("Send test code") }
                    }
                }
            }

            Section("Away from home") {
                ListItem(
                    colors = ListItemDefaults.colors(containerColor = androidx.compose.ui.graphics.Color.Transparent),
                    headlineContent = { Text("Use the relay") },
                    supportingContent = {
                        Text("When the laptop is not on the same Wi-Fi, send the code through ntfy.sh. " +
                            "It is end-to-end encrypted: the relay sees only scrambled data.")
                    },
                    trailingContent = {
                        Switch(checked = app.store.relayEnabled, onCheckedChange = { app.store.relayEnabled = it })
                    },
                )
            }

            Checklist(resumed)

            Text(
                "This phone: ${app.store.phoneName} · v${BuildConfig.VERSION_NAME}\n" +
                    "Only the code and its source (e.g. “SMS”) are sent, encrypted. Nothing is stored.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(bottom = 24.dp),
            )
        }
    }

    if (choosePair) {
        AlertDialog(
            onDismissRequest = { choosePair = false },
            title = { Text("Pair a laptop") },
            text = { Text("On the laptop run  otp pair. Then scan its QR code, or type the code shown under it.") },
            confirmButton = {
                Button(onClick = { choosePair = false; onPair(PairMode.Qr) }) {
                    Icon(Icons.Filled.QrCodeScanner, null, Modifier.size(18.dp)); Spacer(Modifier.width(8.dp)); Text("Scan QR")
                }
            },
            dismissButton = {
                TextButton(onClick = { choosePair = false; onPair(PairMode.Code) }) {
                    Icon(Icons.Filled.Keyboard, null, Modifier.size(18.dp)); Spacer(Modifier.width(8.dp)); Text("Enter code")
                }
            },
        )
    }
    toRemove?.let { l ->
        AlertDialog(
            onDismissRequest = { toRemove = null },
            title = { Text("Remove ${l.name}?") },
            text = { Text("Codes will no longer be sent to it. To remove this phone on the laptop too, run  otp unpair  there.") },
            confirmButton = { Button(onClick = { app.store.removeLaptop(l.id); toRemove = null }) { Text("Remove") } },
            dismissButton = { TextButton(onClick = { toRemove = null }) { Text("Cancel") } },
        )
    }
}

@Composable
private fun StatusCard(active: Boolean, sources: List<String>, onChange: (Boolean) -> Unit) {
    Card(
        colors = CardDefaults.cardColors(
            containerColor = if (active) MaterialTheme.colorScheme.primaryContainer else MaterialTheme.colorScheme.surfaceVariant,
        ),
        shape = RoundedCornerShape(28.dp),
    ) {
        Row(Modifier.fillMaxWidth().padding(20.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(if (active) "Sending codes" else "Paused", style = MaterialTheme.typography.headlineSmall)
                Text(
                    when {
                        !active -> "Codes stay on the phone until you resume."
                        sources.isEmpty() -> "No sources chosen yet."
                        else -> "Codes from ${sources.joinToString(", ")} appear on your laptop."
                    },
                    style = MaterialTheme.typography.bodyMedium,
                )
            }
            Switch(checked = active, onCheckedChange = onChange)
        }
    }
}

@Composable
private fun Section(title: String, content: @Composable () -> Unit) {
    Column {
        Text(title, style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(start = 8.dp, bottom = 8.dp))
        Card(shape = RoundedCornerShape(24.dp)) { content() }
    }
}

@Composable
private fun LaptopRow(l: Laptop, onRemove: () -> Unit) {
    val status = when {
        l.lastError != null && l.lastErrorAt >= maxOf(l.lastOk, l.lastRelay) -> l.lastError
        l.lastRelay > l.lastOk -> "Last code sent via the relay " +
            DateUtils.getRelativeTimeSpanString(l.lastRelay).toString().lowercase() + " (no receipt)"
        l.lastOk > 0 -> "Last code delivered " + DateUtils.getRelativeTimeSpanString(l.lastOk).toString().lowercase()
        else -> "Paired. No code sent yet."
    }
    val problem = l.lastError != null && l.lastErrorAt >= maxOf(l.lastOk, l.lastRelay)
    ListItem(
        colors = ListItemDefaults.colors(containerColor = androidx.compose.ui.graphics.Color.Transparent),
        leadingContent = { Icon(if (problem) Icons.Filled.Warning else Icons.Filled.Laptop, null,
            tint = if (problem) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.primary) },
        headlineContent = { Text(l.name) },
        supportingContent = { Text(status, color = if (problem) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant) },
        trailingContent = { IconButton(onClick = onRemove) { Icon(Icons.Filled.Delete, "Remove") } },
    )
}

// ── Setup checklist ──────────────────────────────────────────────────

@Composable
private fun Checklist(refresh: Int) {
    val context = LocalContext.current
    var tick by remember { mutableIntStateOf(0) }
    val key = refresh + tick
    val smsOk = remember(key) { granted(context, Manifest.permission.RECEIVE_SMS) }
    val notifOk = remember(key) { granted(context, Manifest.permission.POST_NOTIFICATIONS) }
    val batteryOk = remember(key) {
        context.getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(context.packageName)
    }
    val askSms = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { tick++ }
    val askNotif = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { tick++ }

    Section("Setup") {
        Step(Icons.Filled.Sms, "Read incoming SMS", "Needed to find codes in SMS.", smsOk, "Allow") {
            askSms.launch(Manifest.permission.RECEIVE_SMS)
        }
        HorizontalDivider()
        Step(Icons.Filled.BatteryChargingFull, "Work in the background",
            "Lets codes arrive while the phone sleeps.", batteryOk, "Allow") {
            @Suppress("BatteryLife")
            context.startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                Uri.parse("package:${context.packageName}")))
        }
        if (Build.MANUFACTURER.equals("samsung", ignoreCase = true)) {
            HorizontalDivider()
            Step(Icons.Filled.BatteryChargingFull, "Samsung: never put to sleep",
                "App info → Battery → Unrestricted. Also Settings → Battery → Background usage limits → " +
                    "Never sleeping apps → add OTP Bridge.", null, "Open") {
                context.startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                    Uri.parse("package:${context.packageName}")))
            }
        }
        HorizontalDivider()
        Step(Icons.Filled.Notifications, "Tell me about delivery problems",
            "Optional. Never shows the code.", notifOk, "Allow") {
            askNotif.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
        HorizontalDivider()
        Step(Icons.Filled.Dashboard, "Quick Settings tile", "Pause or resume from the notification shade.",
            null, "Add") { requestTile(context) }
    }
}

private fun granted(context: Context, permission: String) =
    context.checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED

private fun requestTile(context: Context) {
    val sbm = context.getSystemService(StatusBarManager::class.java)
    sbm.requestAddTileService(
        ComponentName(context, PauseTileService::class.java),
        "OTP Bridge",
        AndroidIcon.createWithResource(context, R.drawable.ic_tile),
        context.mainExecutor,
    ) { }
}

/** One checklist line. [done] = null means "can't be checked automatically". */
@Composable
private fun Step(icon: ImageVector, title: String, text: String, done: Boolean?, action: String, onAction: () -> Unit) {
    ListItem(
        colors = ListItemDefaults.colors(containerColor = androidx.compose.ui.graphics.Color.Transparent),
        leadingContent = {
            when (done) {
                true -> Icon(Icons.Filled.CheckCircle, "Done", tint = MaterialTheme.colorScheme.primary)
                false -> Icon(Icons.Filled.RadioButtonUnchecked, "Not done", tint = MaterialTheme.colorScheme.error)
                null -> Icon(icon, null)
            }
        },
        headlineContent = { Text(title) },
        supportingContent = { Text(text) },
        trailingContent = {
            if (done != true) TextButton(onClick = onAction) { Text(action) }
        },
    )
}
