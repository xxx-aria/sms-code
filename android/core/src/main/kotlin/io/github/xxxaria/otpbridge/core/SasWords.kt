package io.github.xxxaria.otpbridge.core

/**
 * The 256 words for the pairing check. Must be identical, in the same order, to
 * laptop/src/otp_bridge/sas_words.py (a test compares them via the shared vectors).
 */
object SasWords {
    val WORDS: List<String> = listOf(
        "bear", "bee", "bird", "boar", "bull", "camel", "cat", "crab", "crow", "deer", "dog", "dove",
        "duck", "eagle", "eel", "elk", "fish", "fox", "frog", "goat", "goose", "hawk", "horse", "koala",
        "lamb", "lion", "llama", "mole", "moose", "mouse", "mule", "newt", "owl", "panda", "pig", "pony",
        "puma", "rabbit", "raven", "seal", "shark", "sheep", "snail", "snake", "swan", "tiger", "toad", "trout",
        "turtle", "whale", "wolf", "zebra", "apple", "apricot", "banana", "bean", "berry", "bread", "butter", "cake",
        "candy", "carrot", "cherry", "coffee", "cookie", "corn", "grape", "honey", "lemon", "lime", "mango", "melon",
        "milk", "olive", "onion", "orange", "peach", "pear", "pepper", "pizza", "plum", "potato", "rice", "salad",
        "salt", "soup", "sugar", "tea", "toast", "tomato", "walnut", "cheese", "beach", "cloud", "coral", "desert",
        "field", "flame", "forest", "frost", "garden", "hill", "island", "lake", "leaf", "maple", "meadow", "moon",
        "ocean", "pebble", "pine", "planet", "rain", "river", "rock", "rose", "sand", "shell", "sky", "snow",
        "spring", "star", "stone", "storm", "sun", "thunder", "tree", "tulip", "valley", "wave", "wind", "winter",
        "anchor", "arrow", "bag", "ball", "basket", "bell", "bike", "boat", "book", "bottle", "bowl", "box",
        "brick", "brush", "bucket", "button", "camera", "candle", "car", "chair", "clock", "coin", "comb", "cup",
        "desk", "door", "drum", "fork", "glass", "guitar", "hammer", "hat", "helmet", "kettle", "key", "kite",
        "ladder", "lamp", "lock", "mirror", "needle", "pencil", "piano", "pillow", "plate", "rocket", "rope", "ruler",
        "scarf", "shoe", "sofa", "spoon", "table", "tent", "ticket", "train", "trumpet", "umbrella", "wallet", "window",
        "amber", "black", "blue", "bronze", "brown", "copper", "gold", "green", "purple", "red", "silver", "white",
        "attic", "bridge", "cabin", "castle", "cave", "city", "farm", "harbor", "house", "igloo", "library", "market",
        "museum", "palace", "park", "school", "street", "tower", "village", "garage", "cactus", "circle", "crown", "diamond",
        "dragon", "dream", "engine", "feather", "flag", "flute", "ghost", "giant", "jacket", "jewel", "jungle", "magnet",
        "marble", "medal", "motor", "orbit", "paper", "parrot", "puzzle", "robot", "saddle", "signal", "spider", "sunset",
        "sword", "violin", "wizard", "laser",
    )

    init {
        check(WORDS.size == 256 && WORDS.toSet().size == 256) { "the word list must have 256 unique words" }
    }

    fun wordsFor(digest: ByteArray): List<String> = digest.map { WORDS[it.toInt() and 0xff] }
}
