package ir.dbot.receipts

internal const val CAPTURE_KEY="allow_screenshots"
// A single window policy. Compose dialogs and menus inherit it from their parent.
internal fun shouldSecureWindow(optedIn:Boolean)=!optedIn
