package ir.dbot.receipts

internal enum class PulseTone { INFO, GOOD, WAITING, REVIEW, ERROR, NEUTRAL }
internal fun receiptTone(status:String):PulseTone=when(status) {
    "confirmed","approved"->PulseTone.GOOD
    "waiting","queued","processing","running","delivering"->PulseTone.WAITING
    "review","suggested","simulated","attention"->PulseTone.REVIEW
    "rejected","cancelled"->PulseTone.ERROR
    else->PulseTone.NEUTRAL
}
internal enum class AccessUiState { NOT_REQUIRED, GRANTED, OFF, NOT_GRANTED, DENIED, DENIED_OR_RESTRICTED }
internal fun accessUiState(required:Boolean,granted:Boolean,enabled:Boolean,attempted:Boolean,rationale:Boolean):AccessUiState=when {
    !required->AccessUiState.NOT_REQUIRED
    granted && enabled->AccessUiState.GRANTED
    granted->AccessUiState.OFF
    !attempted->AccessUiState.NOT_GRANTED
    rationale->AccessUiState.DENIED
    else->AccessUiState.DENIED_OR_RESTRICTED
}
internal fun dashboardTotal(payload:Json):Long? {
    val amounts=payload.optJSONArray("confirmed_hourly_irt") ?: return null
    val hour=payload.optInt("local_hour",-1)
    if(amounts.length()!=24 || hour !in 0..23)return null
    var total=0L
    for(i in 0..hour){
        val value=amounts.optLong(i,-1)
        if(value<0 || total>Long.MAX_VALUE-value)return null
        total+=value
    }
    return total
}
