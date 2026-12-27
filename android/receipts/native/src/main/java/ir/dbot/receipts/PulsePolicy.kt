package ir.dbot.receipts

internal enum class PulseTone { INFO, GOOD, WAITING, REVIEW, ERROR, NEUTRAL }
internal fun receiptTone(status:String):PulseTone=when(status) {
    "confirmed","approved"->PulseTone.GOOD
    "waiting","queued","processing","running","delivering"->PulseTone.WAITING
    "review","suggested","simulated","attention"->PulseTone.REVIEW
    "rejected","cancelled"->PulseTone.ERROR
    else->PulseTone.NEUTRAL
}
internal enum class AccessUiState { NOT_REQUIRED, GRANTED, NOT_GRANTED, DENIED, RESTRICTED }
internal fun accessUiState(required:Boolean,granted:Boolean,restricted:Boolean,denied:Boolean)=when {
    !required->AccessUiState.NOT_REQUIRED
    granted->AccessUiState.GRANTED
    restricted->AccessUiState.RESTRICTED
    denied->AccessUiState.DENIED
    else->AccessUiState.NOT_GRANTED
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

/** Display only sources which the existing routing policy would accept for this receiver. */
internal fun receiverChannels(p:Json,now:Long,sms:String?,certificate:(String)->String):Set<Channel> {
    if(p.str("role")!="device")return emptySet()
    val a=p.optJSONObject("account") ?: return emptySet()
    val candidates=if(a.has("bank_id"))a.rows("sources").map{it.str("app_package") to it.str("notification_title")}
        else listOf(a.str("package") to a.str("title"),a.str("sms_package") to a.str("sms_title"))
    return candidates.mapNotNull{(pkg,title)->
        if(pkg.isBlank() || title.isBlank() || Routing.source(p,pkg,title,certificate(pkg),sms,now)==null)null
        else channel(pkg)
    }.toSet()
}

internal fun Profile.belongsTo(owner:Profile)=device && host==owner.host && project==owner.project &&
    (id==owner.id || parent==owner.id)
