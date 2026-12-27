package ir.dbot.receipts

/**
 * Default-deny privacy policy. This is separate from all permission and capture
 * mechanisms. Pairing credentials, live receipt details and bank-source samples
 * cannot be exposed through the presentation opt-in.
 */
internal fun shouldSecureWindow(screen:Screen,optedIn:Boolean):Boolean {
    if(!optedIn || screen.id.isBlank() || screen.adding || screen.loading || screen.image!=null)return true
    if(screen.demo && screen.id=="demo")return false
    return screen.detail.isNotBlank() || screen.child.isNotBlank() || screen.page==Page.BANK
}
