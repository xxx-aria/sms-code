package io.github.xxxaria.otpbridge.core

import org.junit.Assert.assertEquals
import org.junit.Test

class CodeDetectorTest {

    private fun check(cases: List<Pair<String, String?>>) {
        val failures = cases.mapNotNull { (text, expected) ->
            val got = CodeDetector.find(text)
            if (got == expected) null else "expected=$expected got=$got  ←  $text"
        }
        assertEquals(failures.joinToString("\n"), 0, failures.size)
    }

    @Test fun `ukrainian messages`() = check(listOf(
        "Ваш код підтвердження: 482913. Нікому не повідомляйте його." to "482913",
        "Код для входу в Дія: 7731" to "7731",
        "482913 - ваш одноразовий пароль. Діє 5 хвилин." to "482913",
        "Пароль: 57190243. Не повідомляйте його нікому, навіть працівникам банку." to "57190243",
        "Код підтвердження операції по картці *4417: 380215. Сума 1500.00 UAH." to "380215",
        "monobank: код 4829 для підтвердження входу" to "4829",
        "Ваш код: 123-456" to "123456",
        "Підтвердіть оплату 249,90 грн кодом 6618" to "6618",
        "Код отримання посилки 4471. Нова пошта, відділення №12" to "4471",
        "Код для входу 482913, діє 15 хвилин" to "482913",
        "Ваш пароль для входу в Приват24: 8201. Нікому не кажіть пароль!" to "8201",
        "Kyivstar: ваш код верифікації 5512 33" to "551233",
    ))

    @Test fun `english messages`() = check(listOf(
        "G-482913 is your Google verification code." to "482913",
        "Your WhatsApp code: 482-913. Don't share this code with others" to "482913",
        "Telegram code: 48291" to "48291",
        "Your verification code is 739104. It expires in 10 minutes." to "739104",
        "Use 6291 as your one-time password to sign in" to "6291",
        "Your Uber code is 1847. Never share this code." to "1847",
        "Amazon: Your OTP is 553201. Do not share it with anyone." to "553201",
        "Microsoft account security code: 0425" to "0425",
        "Your code is 123456.\n\n@example.com #123456" to "123456",
        "<#> Your login code is 902341 FA+9qCX9VSu" to "902341",
        "Apple ID Code: 728461. Don't share it with anyone." to "728461",
        "Your PIN for the parcel locker is 4410" to "4410",
        "Enter 1234 5678 to confirm your login" to "12345678",
    ))

    @Test fun `russian messages`() = check(listOf(
        "Код подтверждения: 381920. Никому не сообщайте." to "381920",
        "Ваш пароль для входа: 4416" to "4416",
        "Одноразовый код 77120 для оплаты 349 руб." to "77120",
        "Никому не говорите код! 2291 — код для входа в приложение" to "2291",
    ))

    @Test fun `amounts dates times and phone numbers are not codes`() = check(listOf(
        "Списано 1500.00 UAH. Баланс 23418.55 UAH. Код операції не потрібен" to null,
        "Сума 2500 грн. Код не надсилайте нікому." to null,
        "Your code will arrive on 28.12.2026 at 14:30" to null,
        "Код акції діє до 2026-12-31" to null,
        "Зателефонуйте за кодом на 0800 500 335" to null,
        "Your confirmation: call +380671234567" to null,
        "Код відповіді: 067 123 45 67" to null,
        "Оплата карткою **** 4417 підтверджена. Код не потрібен" to null,
        "Замовлення №48291374 підтверджено" to null,
        "Order #48291374 confirmed" to null,
        "Знижка 15% за кодом" to null,
        "Your package 4471 arrived" to null, // no keyword
        "Привіт! Зустрінемось о 1530 біля метро?" to null,
        "Промокод 2026 на знижку" to null,
        "Use promo code 2026 for 10% off" to null,
        "Tracking 1Z999AA10123456784 — delivery code confirmed" to null,
        "" to null,
    ))

    @Test fun `notification texts (title + body)`() = check(listOf(
        "Bolt\nYour Bolt code is 4410. Don't share it." to "4410",
        "Google\nG-482913 is your Google verification code." to "482913",
        "monobank\nКод для входу: 7731" to "7731",
        "Ваш код підтвердження\n553 201" to "553201",
        "Viber\nОлена: привіт, як справи?" to null,
        "Viber\nОлена: мій номер 067 123 45 67" to null,
        "Gmail · Nova Poshta\nКод отримання посилки 4471" to "4471",
        "Сповіщення від банку\nСписано 249,90 грн. Баланс 1200 грн" to null,
    ))

    @Test fun `codes split into small groups right after the keyword`() = check(listOf(
        "Ваш код: 69 67 1488" to "69671488",
        "Код 12 34 56" to "123456",
        "Your code: 48 29 13" to "482913",
        "Код 4829 5 хв" to "4829",
        "Тел.: 234 56 78. Ваш код: 4829" to "4829",
        "Код дійсний до 28-12-2026" to null,
        "Ваш код діє 5 хвилин. Тел. гарячої лінії 234 56 78" to null,
        "Код відповіді: 067 123 45 67" to null,
        "Your verification code is ready. Call us: 0800 500 335" to null,
    ))

    @Test fun `codes with letters and digits`() = check(listOf(
        "Your Steam Guard code: F3K9P" to "F3K9P",
        "Код підтвердження: X7K9P2" to "X7K9P2",
        "Код підтвердження транзакції: X7K9P2" to "X7K9P2",
        "Your verification code is a8f3k2" to "a8f3k2",
        "Order 55120 — your code is X7K9P2" to "X7K9P2",
        "Ваш код: AB12CD. Нікому не повідомляйте." to "AB12CD",
        "G-482913 is your Google verification code." to "482913",
        "Your code expires at 10am" to null,
        "Code valid for 15min" to null,
        "Your code: SMS" to null,
        "Open example.com/a8f3k2 to see your code" to null,
        "Use code SAVE2026 at checkout for 20% off" to null,
        "Знижка 15% за промокодом SALE15" to null,
        "Код: 4829. ID: A1B2C3" to "4829",
        "Your login code for S26 is ready" to null,
    ))

    @Test fun `codes with hyphens are taken whole, never in part`() = check(listOf(
        "Ваш код: VSJS76-5" to "VSJS76-5",
        "Code: AB-1234" to "AB-1234",
        "Код 1234-A" to "1234-A",
        "Your code: G-482913" to "482913",
        "Your code is 482-913" to "482913",
        "Код: ABCD-EFGH-1234" to null,
        "Код: VSJS76-5X9Q2" to null,
        "Code: VSJS76-" to "VSJS76",
        "COVID-19 test: your code is ready" to null,
    ))

    @Test fun `finds a code in a text even when its digits are grouped`() {
        assertEquals(true, CodeDetector.textContains("Ваш код: 482 913", "482913"))
        assertEquals(true, CodeDetector.textContains("Code 482-913", "482913"))
        assertEquals(true, CodeDetector.textContains("Код 482913.", "482913"))
        assertEquals(false, CodeDetector.textContains("Код 482 914", "482913"))
        assertEquals(false, CodeDetector.textContains("No code here", "482913"))
    }

    @Test fun `the code next to the keyword wins over other numbers`() = check(listOf(
        "Переказ 1200 грн на картку *5521. Код підтвердження: 904412" to "904412",
        "Ваш код 4829. Довідка: 0800 500 335" to "4829",
        "Order 55120 — your verification code is 883104" to "883104",
    ))
}
