package io.github.xxxaria.otpbridge.ui

import android.content.Intent
import android.provider.Settings
import android.text.format.DateUtils
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Apps
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.Sms
import androidx.compose.material.icons.filled.VisibilityOff
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.ListItem
import androidx.compose.material3.ListItemDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.core.graphics.drawable.toBitmap
import androidx.lifecycle.compose.LifecycleResumeEffect
import io.github.xxxaria.otpbridge.OtpApp
import io.github.xxxaria.otpbridge.notify.AppSources
import io.github.xxxaria.otpbridge.notify.CodeListener
import io.github.xxxaria.otpbridge.notify.InstalledApp

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SourcesScreen(onBack: () -> Unit) {
    val context = LocalContext.current
    val app = context.applicationContext as OtpApp
    val store = app.store
    val version by store.version.collectAsState()
    var resumed by remember { mutableIntStateOf(0) }
    LifecycleResumeEffect(Unit) {
        resumed++
        onPauseOrDispose { }
    }
    var adding by remember { mutableStateOf(false) }

    val installed = remember { AppSources.launchable(context).map { it.pkg }.toSet() }
    val listed = remember(version) {
        store.listedApps { AppSources.SUGGESTED.filter { it in installed } }
    }
    val enabled = remember(version) { store.sourceApps }
    val readAccess = remember(version, resumed) { AppSources.canReadNotifications(context) }
    val seeHidden = remember(version, resumed) { AppSources.canSeeHiddenCodes(context) }
    val hidden = remember(version) { store.hiddenSeen }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("Code sources") },
                navigationIcon = { IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back") } },
            )
        },
    ) { padding ->
        Column(
            Modifier.padding(padding).verticalScroll(rememberScrollState()).padding(horizontal = 16.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            Card(shape = RoundedCornerShape(24.dp)) {
                ListItem(
                    colors = ListItemDefaults.colors(containerColor = Color.Transparent),
                    leadingContent = { Icon(Icons.Filled.Sms, null) },
                    headlineContent = { Text("SMS") },
                    supportingContent = { Text("Incoming text messages") },
                    trailingContent = { Switch(checked = store.smsEnabled, onCheckedChange = { store.smsEnabled = it }) },
                )
            }

            if (enabled.isNotEmpty() && !readAccess) {
                Warning(
                    "Notification access is off",
                    "OTP Bridge needs it to read codes from the apps below. The easiest way: on the laptop run " +
                        "otp phone setup. Or allow it here.",
                    "Allow",
                ) {
                    context.startActivity(
                        Intent(Settings.ACTION_NOTIFICATION_LISTENER_DETAIL_SETTINGS)
                            .putExtra(Settings.EXTRA_NOTIFICATION_LISTENER_COMPONENT_NAME,
                                CodeListener.component(context).flattenToString())
                    )
                }
            }
            if (enabled.isNotEmpty() && seeHidden == false) {
                val when_ = hidden?.let { (at, appName) ->
                    " Android already hid a code from $appName " +
                        DateUtils.getRelativeTimeSpanString(at).toString().lowercase() + "."
                }.orEmpty()
                Warning(
                    "Android hides codes in notifications",
                    "To let OTP Bridge see them, turn on Wireless debugging and run  otp phone setup  on the laptop " +
                        "once.$when_",
                    null,
                ) {}
            }

            Column {
                Text("Apps", style = MaterialTheme.typography.titleMedium,
                    modifier = Modifier.padding(start = 8.dp, bottom = 8.dp))
                Card(shape = RoundedCornerShape(24.dp)) {
                    if (listed.isEmpty()) {
                        Text("No apps yet. Add the apps that send you codes, e.g. Viber or Gmail.",
                            modifier = Modifier.padding(16.dp))
                    }
                    listed.forEachIndexed { i, pkg ->
                        if (i > 0) HorizontalDivider()
                        AppRow(
                            pkg = pkg,
                            checked = pkg in enabled,
                            onCheck = { on -> store.sourceApps = if (on) enabled + pkg else enabled - pkg },
                            onRemove = {
                                store.sourceApps = enabled - pkg
                                store.setListedApps(listed - pkg)
                            },
                        )
                    }
                    FilledTonalButton(onClick = { adding = true }, modifier = Modifier.padding(16.dp)) {
                        Icon(Icons.Filled.Add, null, Modifier.size(18.dp))
                        Text("  Add app")
                    }
                }
                Text(
                    "Tip: tick Messages too. It also catches codes sent as chats (RCS), and codes Android may " +
                        "delay for SMS in the future.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(8.dp),
                )
            }

            Card(shape = RoundedCornerShape(24.dp), modifier = Modifier.padding(bottom = 24.dp)) {
                ListItem(
                    colors = ListItemDefaults.colors(containerColor = Color.Transparent),
                    headlineContent = { Text("Remove the code notification") },
                    supportingContent = { Text("After a laptop received the code, clear that notification from the shade.") },
                    trailingContent = {
                        Switch(checked = store.dismissAfterSend, onCheckedChange = { store.dismissAfterSend = it })
                    },
                )
            }
        }
    }

    if (adding) {
        AddAppDialog(
            exclude = listed.toSet(),
            onAdd = { pkg ->
                store.setListedApps(listed + pkg)
                store.sourceApps = enabled + pkg
                adding = false
            },
            onDismiss = { adding = false },
        )
    }
}

@Composable
private fun AppIcon(pkg: String) {
    val context = LocalContext.current
    val bitmap = remember(pkg) { AppSources.icon(context, pkg)?.toBitmap(96, 96)?.asImageBitmap() }
    if (bitmap != null) Image(bitmap, null, Modifier.size(36.dp)) else Icon(Icons.Filled.Apps, null, Modifier.size(36.dp))
}

@Composable
private fun AppRow(pkg: String, checked: Boolean, onCheck: (Boolean) -> Unit, onRemove: () -> Unit) {
    val context = LocalContext.current
    val label = remember(pkg) { AppSources.label(context, pkg) }
    ListItem(
        colors = ListItemDefaults.colors(containerColor = Color.Transparent),
        leadingContent = { AppIcon(pkg) },
        headlineContent = { Text(label) },
        trailingContent = {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Checkbox(checked = checked, onCheckedChange = onCheck)
                IconButton(onClick = onRemove) { Icon(Icons.Filled.Close, "Remove $label") }
            }
        },
        modifier = Modifier,
    )
}

@Composable
private fun AddAppDialog(exclude: Set<String>, onAdd: (String) -> Unit, onDismiss: () -> Unit) {
    val context = LocalContext.current
    var query by remember { mutableStateOf("") }
    val apps: List<InstalledApp> = remember {
        val all = AppSources.launchable(context).filter { it.pkg !in exclude }
        val recent = CodeListener.recentPackages()
        // Apps that showed notifications recently first, then the usual code senders, then A–Z.
        all.sortedWith(compareBy(
            { if (it.pkg in recent) recent.indexOf(it.pkg) else Int.MAX_VALUE },
            { if (it.pkg in AppSources.SUGGESTED) 0 else 1 },
            { it.label.lowercase() },
        ))
    }
    val shown = apps.filter { query.isBlank() || it.label.contains(query, ignoreCase = true) }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Add an app") },
        text = {
            Column {
                OutlinedTextField(
                    value = query, onValueChange = { query = it }, singleLine = true,
                    leadingIcon = { Icon(Icons.Filled.Search, null) }, placeholder = { Text("Search") },
                    modifier = Modifier.fillMaxWidth(),
                )
                LazyColumn(Modifier.heightIn(max = 420.dp)) {
                    items(shown, key = { it.pkg }) { a ->
                        ListItem(
                            colors = ListItemDefaults.colors(containerColor = Color.Transparent),
                            leadingContent = { AppIcon(a.pkg) },
                            headlineContent = { Text(a.label) },
                            modifier = Modifier.padding(vertical = 0.dp),
                            trailingContent = { TextButton(onClick = { onAdd(a.pkg) }) { Text("Add") } },
                        )
                    }
                }
            }
        },
        confirmButton = {},
        dismissButton = { TextButton(onClick = onDismiss) { Text("Close") } },
    )
}

@Composable
private fun Warning(title: String, text: String, action: String?, onAction: () -> Unit) {
    Card(
        shape = RoundedCornerShape(24.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.errorContainer),
    ) {
        ListItem(
            colors = ListItemDefaults.colors(containerColor = Color.Transparent),
            leadingContent = { Icon(Icons.Filled.VisibilityOff, null, tint = MaterialTheme.colorScheme.onErrorContainer) },
            headlineContent = { Text(title, color = MaterialTheme.colorScheme.onErrorContainer) },
            supportingContent = { Text(text, color = MaterialTheme.colorScheme.onErrorContainer) },
            trailingContent = action?.let { { TextButton(onClick = onAction) { Text(it) } } },
        )
    }
}
