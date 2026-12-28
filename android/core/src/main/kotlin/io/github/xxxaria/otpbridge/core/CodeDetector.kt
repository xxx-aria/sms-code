package io.github.xxxaria.otpbridge.core

/**
 * Finds a one-time code (4–8 digits) in a message, in Ukrainian, English or Russian.
 *
 * Strict on purpose: a code is only taken when a keyword such as "код", "code",
 * "пароль" or "підтвердження" is close by. Amounts, dates, times, phone numbers,
 * card numbers and order numbers are skipped. Only the code leaves the phone.
 */
object CodeDetector {

    /** How far (in characters) a keyword may be from the code. */
    private const val MAX_DISTANCE = 50

    private val KEYWORDS = Regex(
        listOf(
            // Ukrainian / Russian (shared stems first)
            "(?<!промо)(?<!промо-)код",
            "пароль", "парол[яю]",
            "підтвердж", "підтверд", "подтвержд", "подтверд",
            "одноразов", "верифікац", "верификац", "автентифікац", "аутентификац",
            "вход[ау]?\\b", "вхід", "входу",
            "\\bпін\\b", "\\bпин\\b",
            // English
            "(?<!promo )(?<!promo)(?<!zip )(?<!post)code",
            "passcode", "password", "passwort",
            "\\bpin\\b", "\\botp\\b", "\\b2fa\\b",
            "verif", "confirm", "one[- ]time", "authenticat", "\\blog ?in\\b", "sign[- ]in",
        ).joinToString("|"),
        setOf(RegexOption.IGNORE_CASE),
    )

    /** Runs of digit groups separated by one space or hyphen, e.g. "482 913", "067-123-45-67". */
    private val CHAIN = Regex("\\+?[0-9]+(?:[ \\-][0-9]+)*")

    private val CURRENCY_AFTER = Regex(
        "^\\s?(грн|uah|₴|usd|\\$|eur|€|руб|р\\.|rub|₽|pln|zł|zl|gbp|£|kzt|тг|сум|uzs|byn|mdl|lei)",
        RegexOption.IGNORE_CASE,
    )
    private val CURRENCY_BEFORE = Regex("(\\$|€|£|₴|₽|uah|usd|eur)\\s?$", RegexOption.IGNORE_CASE)
    private val NUMBER_LABEL_BEFORE = Regex("(№|#|no\\.|n°|nr\\.?|id:?)\\s?$", RegexOption.IGNORE_CASE)
    private val CARD_BEFORE = Regex("(картк|карт[аиуы]|карта|card|рахун|счет|счёт|account|ending|закінч|оканч)[^0-9]{0,12}$",
        RegexOption.IGNORE_CASE)
    private val MASK_CHARS = setOf('*', '•', '·', '…', 'x', 'X', '×', '#', '№')

    private data class Candidate(val code: String, val start: Int, val end: Int)

    fun find(text: String): String? {
        if (text.isBlank()) return null
        val normalized = text.replace(' ', ' ').replace(' ', ' ').replace(' ', ' ')
        val keywords = KEYWORDS.findAll(normalized).map { it.range }.toList()
        if (keywords.isEmpty()) return null

        return candidates(normalized)
            .map { c -> c to keywords.minOf { k -> distance(c, k) } }
            .filter { (_, d) -> d <= MAX_DISTANCE }
            .minByOrNull { (c, d) -> d * 10_000 + c.start }
            ?.first?.code
    }

    /** Whether [text] shows [code], also when its digits are grouped ("482 913", "482-913"). */
    fun textContains(text: String, code: String): Boolean =
        text.replace(GROUP_SEPARATOR, "").contains(code)

    private val GROUP_SEPARATOR = Regex("(?<=[0-9])[ \\-\u00A0](?=[0-9])")

    private fun distance(c: Candidate, k: IntRange): Int = when {
        k.last < c.start -> c.start - k.last - 1
        k.first >= c.end -> k.first - c.end
        else -> 0
    }

    private fun candidates(text: String): List<Candidate> {
        val out = mutableListOf<Candidate>()
        for (m in CHAIN.findAll(text)) {
            val start = m.range.first
            val end = m.range.last + 1
            val raw = m.value
            val groups = raw.removePrefix("+").split(' ', '-')
            val lengths = groups.map { it.length }

            if (raw.startsWith("+") || looksLikePhone(lengths)) continue
            if (!separatedBefore(text, start) || !separatedAfter(text, end)) continue
            if (CURRENCY_AFTER.containsMatchIn(text.substring(end, minOf(text.length, end + 6)))) continue
            if (CURRENCY_BEFORE.containsMatchIn(text.substring(maxOf(0, start - 5), start))) continue
            if (NUMBER_LABEL_BEFORE.containsMatchIn(text.substring(maxOf(0, start - 5), start))) continue

            if (groups.size == 2 && (lengths == listOf(3, 3) || lengths == listOf(4, 4))) {
                out += Candidate(groups.joinToString(""), start, end)
                continue
            }
            // Otherwise every group on its own: "482913 15 хвилин" → 482913. A short group next to
            // other digits ("5512 33") is ambiguous: better no code than a wrong half of one.
            var offset = start
            for (g in groups) {
                val gStart = text.indexOf(g, offset)
                val gEnd = gStart + g.length
                offset = gEnd
                if (g.length !in 4..8 || groups.size > 1 && g.length < 6) continue
                if (g.length == 4 && CARD_BEFORE.containsMatchIn(text.substring(maxOf(0, gStart - 30), gStart))) continue
                out += Candidate(g, gStart, gEnd)
            }
        }
        return out
    }

    /** Groups like 067 123 45 67, 0800 500 335 or +380…: never a code. */
    private fun looksLikePhone(lengths: List<Int>): Boolean {
        if (lengths.size >= 3 && lengths.all { it in 2..4 }) return true
        return lengths.size >= 2 && lengths.sum() >= 9 && lengths.all { it <= 4 }
    }

    /** Not glued to letters/digits, not the second half of a date, time, decimal or masked number. */
    private fun separatedBefore(text: String, start: Int): Boolean {
        if (start == 0) return true
        val prev = text[start - 1]
        if (prev.isLetterOrDigit() && !(prev == 'x' || prev == 'X')) return false
        if (prev in MASK_CHARS) return false
        if (prev in ".,:/" && start >= 2 && text[start - 2].isDigit()) return false
        if (prev == '-' && start >= 2 && text[start - 2].isDigit()) return false
        return true
    }

    private fun separatedAfter(text: String, end: Int): Boolean {
        if (end >= text.length) return true
        val next = text[end]
        if (next.isLetterOrDigit()) return false
        if (next in ".,:/" && end + 1 < text.length && text[end + 1].isDigit()) return false
        if (next == '%' || next == '°') return false
        return true
    }
}
