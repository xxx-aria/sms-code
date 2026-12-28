package io.github.xxxaria.otpbridge.ui

import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.ErrorOutline
import androidx.compose.material.icons.filled.Laptop
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.ListItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

enum class PairMode { Qr, Code }

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun PairScreen(vm: PairViewModel, mode: PairMode, onClose: () -> Unit) {
    val step by vm.step.collectAsState()
    LaunchedEffect(mode) {
        if (mode == PairMode.Qr) vm.startScan() else vm.startCodePairing()
    }
    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text(if (mode == PairMode.Qr) "Scan the QR code" else "Pair with a code") },
                navigationIcon = {
                    IconButton(onClick = onClose) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back") }
                },
            )
        },
    ) { padding ->
        Box(Modifier.padding(padding).fillMaxSize().padding(20.dp)) {
            when (val s = step) {
                PairStep.Scanning -> ScanStep(vm)
                is PairStep.ConfirmQr -> {
                    ScanStep(vm)
                    ConfirmDialog(s.link.name, onPair = { vm.pairWithQr(s.link) }, onCancel = { vm.startScan() })
                }
                PairStep.Searching -> Progress("Looking for a laptop in pairing mode…")
                PairStep.NoneFound -> Message(
                    ok = false,
                    title = "No laptop found",
                    text = "Run otp pair on the laptop. The phone and the laptop must be on the same Wi-Fi.",
                    button = "Search again", onButton = { vm.startCodePairing() },
                )
                is PairStep.ChooseLaptop -> ChooseStep(s.found) { vm.chooseLaptop(it) }
                is PairStep.EnterCode -> CodeStep(s.laptop.name, s.error) { vm.submitCode(s.laptop, it) }
                is PairStep.Words -> WordsStep(s.words, onAnswer = { vm.answerWords(it) })
                is PairStep.Working -> Progress(s.text)
                is PairStep.Done -> Message(
                    ok = true, title = "Paired with ${s.laptopName}",
                    text = "Codes from SMS will now appear on this laptop.",
                    button = "Done", onButton = onClose,
                )
                is PairStep.Failed -> Message(
                    ok = false, title = "Pairing did not work", text = s.message,
                    button = "Try again",
                    onButton = { if (mode == PairMode.Qr) vm.startScan() else vm.startCodePairing() },
                )
            }
        }
    }
}

@Composable
private fun ScanStep(vm: PairViewModel) {
    val context = LocalContext.current
    var allowed by remember {
        mutableStateOf(context.checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED)
    }
    val ask = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { allowed = it }
    var hint by remember { mutableStateOf<String?>(null) }

    Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(16.dp)) {
        Text("On the laptop run  otp pair  and point the camera at the QR code.",
            style = MaterialTheme.typography.bodyLarge, textAlign = TextAlign.Center)
        if (allowed) {
            QrScanner(
                onCode = { hint = vm.onScanned(it) },
                modifier = Modifier.fillMaxWidth().aspectRatio(1f).clip(RoundedCornerShape(28.dp)),
            )
        } else {
            Box(
                Modifier.fillMaxWidth().aspectRatio(1f).clip(RoundedCornerShape(28.dp))
                    .background(MaterialTheme.colorScheme.surfaceVariant),
                contentAlignment = Alignment.Center,
            ) {
                Button(onClick = { ask.launch(Manifest.permission.CAMERA) }) { Text("Allow the camera") }
            }
        }
        hint?.let { Text(it, color = MaterialTheme.colorScheme.error, textAlign = TextAlign.Center) }
    }
}

@Composable
private fun ConfirmDialog(name: String, onPair: () -> Unit, onCancel: () -> Unit) {
    AlertDialog(
        onDismissRequest = onCancel,
        icon = { Icon(Icons.Filled.Laptop, null) },
        title = { Text("Pair with “$name”?") },
        text = {
            Text("Codes from this phone will be sent to that computer. Only pair with your own laptop.")
        },
        confirmButton = { Button(onClick = onPair) { Text("Pair") } },
        dismissButton = { TextButton(onClick = onCancel) { Text("Cancel") } },
    )
}

@Composable
private fun ChooseStep(found: List<io.github.xxxaria.otpbridge.net.FoundLaptop>,
                       onChoose: (io.github.xxxaria.otpbridge.net.FoundLaptop) -> Unit) {
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("Several laptops are waiting. Which one?", style = MaterialTheme.typography.titleMedium)
        for (l in found) {
            Surface(onClick = { onChoose(l) }, shape = RoundedCornerShape(16.dp), tonalElevation = 2.dp) {
                ListItem(headlineContent = { Text(l.name) }, supportingContent = { Text(l.host) },
                    leadingContent = { Icon(Icons.Filled.Laptop, null) })
            }
        }
    }
}

@Composable
private fun CodeStep(laptopName: String, error: String?, onSubmit: (String) -> Unit) {
    var code by remember { mutableStateOf("") }
    val digits = code.filter { it.isDigit() }
    Column(verticalArrangement = Arrangement.spacedBy(16.dp)) {
        Text("Type the code that $laptopName shows under the QR code.", style = MaterialTheme.typography.bodyLarge)
        OutlinedTextField(
            value = code,
            onValueChange = { if (it.count(Char::isDigit) <= 6) code = it },
            label = { Text("Pairing code") },
            placeholder = { Text("123-456") },
            singleLine = true,
            isError = error != null,
            supportingText = { error?.let { Text(it) } },
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
            textStyle = MaterialTheme.typography.headlineSmall,
            modifier = Modifier.fillMaxWidth(),
        )
        Button(onClick = { onSubmit(digits) }, enabled = digits.length == 6, modifier = Modifier.fillMaxWidth()) {
            Text("Continue")
        }
    }
}

@Composable
private fun WordsStep(words: List<String>, onAnswer: (Boolean) -> Unit) {
    Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(20.dp)) {
        Text("Does the laptop show exactly these words?", style = MaterialTheme.typography.titleLarge,
            textAlign = TextAlign.Center)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(10.dp, Alignment.CenterHorizontally),
            verticalArrangement = Arrangement.spacedBy(10.dp)) {
            for (w in words) {
                Surface(color = MaterialTheme.colorScheme.primaryContainer, shape = RoundedCornerShape(14.dp)) {
                    Text(w, fontSize = 24.sp, fontWeight = FontWeight.SemiBold,
                        color = MaterialTheme.colorScheme.onPrimaryContainer,
                        modifier = Modifier.padding(horizontal = 16.dp, vertical = 10.dp))
                }
            }
        }
        Text("This check makes sure nobody is in between. Answer on the laptop too.",
            style = MaterialTheme.typography.bodyMedium, textAlign = TextAlign.Center,
            color = MaterialTheme.colorScheme.onSurfaceVariant)
        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            OutlinedButton(onClick = { onAnswer(false) }, modifier = Modifier.weight(1f)) { Text("They don't match") }
            Button(onClick = { onAnswer(true) }, modifier = Modifier.weight(1f)) { Text("They match") }
        }
    }
}

@Composable
private fun Progress(text: String) {
    Column(Modifier.fillMaxSize(), horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center) {
        CircularProgressIndicator()
        Spacer(Modifier.height(20.dp))
        Text(text, style = MaterialTheme.typography.bodyLarge, textAlign = TextAlign.Center)
    }
}

@Composable
private fun Message(ok: Boolean, title: String, text: String, button: String, onButton: () -> Unit) {
    Column(Modifier.fillMaxSize(), horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center) {
        Icon(if (ok) Icons.Filled.CheckCircle else Icons.Filled.ErrorOutline, null, Modifier.size(64.dp),
            tint = if (ok) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.error)
        Spacer(Modifier.height(16.dp))
        Text(title, style = MaterialTheme.typography.headlineSmall, textAlign = TextAlign.Center)
        Spacer(Modifier.height(8.dp))
        Text(text, style = MaterialTheme.typography.bodyLarge, textAlign = TextAlign.Center,
            color = MaterialTheme.colorScheme.onSurfaceVariant)
        Spacer(Modifier.height(24.dp))
        Button(onClick = onButton) { Text(button) }
    }
}
