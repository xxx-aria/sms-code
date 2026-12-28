package io.github.xxxaria.otpbridge.net

import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

data class HttpResult(val status: Int, val body: JSONObject) {
    val error: String get() = body.optString("error", "HTTP $status")
}

/**
 * POST a JSON object to the laptop. Throws [IOException] when the laptop cannot be
 * reached. Payloads are end-to-end encrypted, so plain HTTP on the LAN is fine.
 */
fun postJson(url: String, body: JSONObject, connectTimeoutMs: Int = 1500, readTimeoutMs: Int = 4000): HttpResult {
    val conn = URL(url).openConnection() as HttpURLConnection
    try {
        conn.requestMethod = "POST"
        conn.connectTimeout = connectTimeoutMs
        conn.readTimeout = readTimeoutMs
        conn.doOutput = true
        conn.useCaches = false
        conn.setRequestProperty("Content-Type", "application/json")
        conn.outputStream.use { it.write(body.toString().toByteArray()) }
        val status = conn.responseCode
        val stream = if (status in 200..299) conn.inputStream else conn.errorStream
        val text = stream?.use { it.readBytes().toString(Charsets.UTF_8) }.orEmpty()
        val json = try {
            if (text.isBlank()) JSONObject() else JSONObject(text)
        } catch (e: Exception) {
            JSONObject()
        }
        return HttpResult(status, json)
    } finally {
        conn.disconnect()
    }
}

/** POST a text body (the relay). Returns the HTTP status; throws [IOException] if unreachable. */
fun postText(url: String, body: String, headers: Map<String, String>, connectTimeoutMs: Int = 3000,
             readTimeoutMs: Int = 4000): Int {
    val conn = URL(url).openConnection() as HttpURLConnection
    try {
        conn.requestMethod = "POST"
        conn.connectTimeout = connectTimeoutMs
        conn.readTimeout = readTimeoutMs
        conn.doOutput = true
        conn.useCaches = false
        headers.forEach { (k, v) -> conn.setRequestProperty(k, v) }
        conn.outputStream.use { it.write(body.toByteArray()) }
        return conn.responseCode
    } finally {
        conn.disconnect()
    }
}
