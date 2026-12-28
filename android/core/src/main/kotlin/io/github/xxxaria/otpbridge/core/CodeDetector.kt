package io.github.xxxaria.otpbridge.core

/**
 * Finds a one-time code in a message, in Ukrainian, English or Russian: 4–8 digits, or
 * 4–8 Latin letters and digits with at least one digit (e.g. X7K9P2).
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
    private val ORDER_BEFORE = Regex("(order|замовлення|заказ|invoice|ticket|квиток|билет)[^0-9a-zA-Z]{0,4}$",
        RegexOption.IGNORE_CASE)

    // Codes with letters: a token of Latin letters and digits, maybe joined by hyphens
    // ("X7K9P2", "VSJS76-5", "AB-1234"). Taken whole or not at all, never a part of it.
    private val ALNUM = Regex("(?<![\\p{L}\\p{N}])[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*(?![\\p{L}\\p{N}])")
    private val GOOGLE_STYLE = Regex("^[A-Za-z]-[0-9]{4,8}$") // "G-482913": the code is the digits
    private val WORD_NUMBER = Regex("^[A-Za-z]{4,}-[0-9]{1,2}$") // "COVID-19", "WIFI-6"
    private val PROMO = Regex("(promo|промо|знижк|скидк|discount|coupon|купон|checkout|%\\s?off|\\bsale\\b|\\bакці)",
        RegexOption.IGNORE_CASE)
    private val UNIT_LIKE = Regex("^[0-9]+[a-z]{1,4}$") // 15min, 10am, 5gb, 2nd
    private val URL_CHARS_BEFORE = setOf('/', '@', '=', '?', '&', '.', '_', '\\')

    private val PHONE_LABEL_BEFORE = Regex("(тел|tel|phone|довідк|справк|hotline|call|дзвон|звон)[^0-9]{0,12}$",
        RegexOption.IGNORE_CASE)
    private val MASK_CHARS = setOf('*', '•', '·', '…', 'x', 'X', '×', '#', '№')

    /** A code split into small groups must follow its keyword closely: "Ваш код: 69 67 1488". */
    private const val GROUPED_MAX_GAP = 12

    private data class Candidate(val code: String, val start: Int, val end: Int)

    fun find(text: String): String? {
        if (text.isBlank()) return null
        val normalized = text.replace(' ', ' ').replace(' ', ' ').replace(' ', ' ')
        val keywords = KEYWORDS.findAll(normalized).map { it.range }.toList()
        if (keywords.isEmpty()) return null

        // Closest to a keyword wins; on a tie, a digits-only code beats one with letters.
        return (candidates(normalized, keywords) + alnumCandidates(normalized))
            .map { c -> c to keywords.minOf { k -> distance(c, k) } }
            .filter { (_, d) -> d <= MAX_DISTANCE }
            .minWithOrNull(compareBy({ it.second }, { it.first.code.any(Char::isLetter) }, { it.first.start }))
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

    private fun candidates(text: String, keywords: List<IntRange>): List<Candidate> {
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
            if (ORDER_BEFORE.containsMatchIn(text.substring(maxOf(0, start - 16), start))) continue

            if (groups.size == 2 && (lengths == listOf(3, 3) || lengths == listOf(4, 4))) {
                out += Candidate(groups.joinToString(""), start, end)
                continue
            }
            // Several small space-separated groups right after the keyword, 4–8 digits in total:
            // "Ваш код: 69 67 1488", "Код 12 34 56". (Phone numbers have 9+ digits.)
            val keywordJustBefore = keywords.any { k -> k.last < start && start - k.last - 1 <= GROUPED_MAX_GAP }
            if (groups.size >= 2 && '-' !in raw && lengths.all { it in 2..4 } && lengths.sum() in 4..8 &&
                keywordJustBefore && !PHONE_LABEL_BEFORE.containsMatchIn(text.substring(maxOf(0, start - 30), start))
            ) {
                out += Candidate(groups.joinToString(""), start, end)
                continue
            }
            // Otherwise every group on its own: "482913 15 хвилин" → 482913, "Код 4829 5 хв" → 4829.
            // A short group right next to other multi-digit groups ("2026-12" in a date) is
            // ambiguous: better no code than a wrong half of one.
            var offset = start
            for ((i, g) in groups.withIndex()) {
                val gStart = text.indexOf(g, offset)
                val gEnd = gStart + g.length
                offset = gEnd
                val neighbourHasDigits = (i > 0 && lengths[i - 1] >= 2) || (i < groups.lastIndex && lengths[i + 1] >= 2)
                if (g.length !in 4..8 || g.length < 6 && neighbourHasDigits) continue
                if (g.length == 4 && CARD_BEFORE.containsMatchIn(text.substring(maxOf(0, gStart - 30), gStart))) continue
                out += Candidate(g, gStart, gEnd)
            }
        }
        return out
    }

    /**
     * Codes with letters ("X7K9P2", "F3K9P", "a8f3k2"). Must contain a digit and a letter and
     * look like a code, not a word with a number: units ("15min", "10am"), parts of links,
     * labelled numbers and anything in a promo message are skipped.
     */
    private fun alnumCandidates(text: String): List<Candidate> {
        if (PROMO.containsMatchIn(text)) return emptyList()
        val out = mutableListOf<Candidate>()
        for (m in ALNUM.findAll(text)) {
            val t = m.value
            val start = m.range.first
            val end = m.range.last + 1
            val compact = t.replace("-", "")
            if (compact.length !in 4..8) continue // too long: never send a part of it
            if (compact.none(Char::isDigit) || compact.none(Char::isLetter) || UNIT_LIKE.matches(t)) continue
            if (GOOGLE_STYLE.matches(t) || WORD_NUMBER.matches(t)) continue
            val transitions = compact.zipWithNext().count { (a, b) -> a.isDigit() != b.isDigit() }
            val codeLike = if (compact.any(Char::isUpperCase)) compact.length >= 5 || transitions >= 2 || '-' in t
                else transitions >= 2
            if (!codeLike) continue
            if (start > 0 && text[start - 1] in URL_CHARS_BEFORE) continue
            if (end < text.length && (text[end] == '/' || text[end] == '@' ||
                    text[end] == '.' && end + 1 < text.length && text[end + 1].isLetterOrDigit())) continue
            if (!separatedBefore(text, start) || !separatedAfter(text, end)) continue
            if (NUMBER_LABEL_BEFORE.containsMatchIn(text.substring(maxOf(0, start - 5), start))) continue
            if (ORDER_BEFORE.containsMatchIn(text.substring(maxOf(0, start - 16), start))) continue
            out += Candidate(t, start, end)
        }
        return out
    }

    /** Groups like 067 123 45 67, 0800 500 335 (9+ digits) or +380…: never a code. */
    private fun looksLikePhone(lengths: List<Int>): Boolean =
        lengths.size >= 4 || lengths.size >= 2 && lengths.sum() >= 9 && lengths.all { it <= 4 }

    /** Not glued to letters/digits, not the second half of a date, time, decimal or masked number. */
    private fun separatedBefore(text: String, start: Int): Boolean {
        if (start == 0) return true
        val prev = text[start - 1]
        if (prev.isLetterOrDigit() && !(prev == 'x' || prev == 'X')) return false
        if (prev in MASK_CHARS) return false
        if (prev in ".,:/" && start >= 2 && text[start - 2].isDigit()) return false
        if (prev == '-' && start >= 2 && text[start - 2].isDigit()) return false
        // "AB-1234" is one code with letters; only a single-letter prefix ("G-482913") leaves the digits.
        if (prev == '-' && start >= 2 && text[start - 2].isLetter() &&
            start >= 3 && text[start - 3].isLetterOrDigit()) return false
        return true
    }

    private fun separatedAfter(text: String, end: Int): Boolean {
        if (end >= text.length) return true
        val next = text[end]
        if (next.isLetterOrDigit()) return false
        if (next in ".,:/" && end + 1 < text.length && text[end + 1].isDigit()) return false
        if (next == '%' || next == '°') return false
        // "VSJS76-5" or "1234-A": the token goes on after the hyphen, so this is only a part of it.
        if (next == '-' && end + 1 < text.length && text[end + 1].isLetterOrDigit()) return false
        return true
    }
}
