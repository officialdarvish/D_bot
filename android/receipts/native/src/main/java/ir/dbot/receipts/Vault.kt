package ir.dbot.receipts

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import org.json.JSONArray
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

// Dedupe normalized transaction fields within one receiver only. No raw text or full PAN.
private fun Json.matchKey():String? {
    if(str("reference").isEmpty() || str("transaction_at").isEmpty())return null
    return listOf("reference","amount_irt","suffix","transaction_at").joinToString("|"){str(it)}
}
private const val REPLAY_WINDOW=24*60*60*1000L
internal fun canArchive(p:Json)=p.rows("_queue").isNotEmpty() &&
    (p.str("_sync") in setOf("access","paused") || p.optJSONObject("_heldIds")?.length()?.let{it>0}==true)

internal fun Json.pending()=rows("_queue").filterNot{optJSONObject("_heldIds")?.has(it.str("event_id"))==true}

internal fun settle(row:Json,id:String,state:Outcome,now:Long) {
    val events=row.rows("_queue")
    val item=events.singleOrNull{it.str("event_id")==id} ?: return
    when(state) {
        Outcome.INVALID -> {
            val held=row.optJSONObject("_heldIds") ?: Json()
            if(!held.has(id))row.put("_invalid",row.optInt("_invalid")+1)
            row.put("_heldIds",held.put(id,true)).put("_warning","invalid_event")
        }
        Outcome.ACK -> {
            item.matchKey()?.let { key ->
                val recent=row.rows("_recent").filter{now-it.optLong("at") in 0..REPLAY_WINDOW}.takeLast(511)
                row.put("_recent",JSONArray(recent).put(json("key" to key.toByteArray().digest(),"at" to now)))
            }
            row.remove("_failures")
            row.remove("_retryAt")
            row.optJSONObject("_heldIds")?.remove(id)
            row.put("_queue",JSONArray(events.filterNot{it===item})).put("_sync","").put("_lastUpload",now)
            if(row.str("_warning")=="full" && row.rows("_queue").size<450) row.remove("_warning")
        }
        else -> return
    }
}

internal fun enqueueEvent(row:Json,event:Json,now:Long):Boolean {
    val queue=row.getJSONArray("_queue")
    val id=event.str("event_id")
    if(id.isNotEmpty() && row.rows("_queue").any{it.str("event_id")==id})return false
    event.matchKey()?.let { key ->
        if(row.pending().any{it.matchKey()==key})return false
        val digest=key.toByteArray().digest()
        if(row.rows("_recent").any{it.str("key")==digest && now-it.optLong("at") in 0..REPLAY_WINDOW})return false
    }
    if(queue.length()>=500) {
        if(!row.has("_missedFrom")) row.put("_missedFrom",now)
        row.put("_missedUntil",now).put("_warning","full").put("_unaccepted",row.optInt("_unaccepted")+1)
        return false
    }
    queue.put(event)
    return true
}

/** B33 wire/storage contract. Profiles and queues remain in the encrypted collection. */
internal class Vault(context:Context) {
    private val prefs=context.applicationContext.getSharedPreferences("receipt_lab",Context.MODE_PRIVATE)
    companion object {
        private const val KEY="dbot-receipts-test"
        private const val COLLECTION="profiles_v2"
        private val lock=Any()
    }
    private fun key():SecretKey {
        val ks=KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        if(ks.containsAlias(KEY)) return ks.getKey(KEY,null) as SecretKey
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES,"AndroidKeyStore").run {
            init(KeyGenParameterSpec.Builder(KEY,KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).setKeySize(256).build())
            generateKey()
        }
    }

    private fun read(name:String, fallback:String=""):String {
        val parts=prefs.getString(name,null)?.split('.',limit=2) ?: return fallback
        return Cipher.getInstance("AES/GCM/NoPadding").run {
            init(Cipher.DECRYPT_MODE,key(),GCMParameterSpec(128,Base64.decode(parts[0],Base64.NO_WRAP)))
            updateAAD(name.toByteArray())
            String(doFinal(Base64.decode(parts[1],Base64.NO_WRAP)),Charsets.UTF_8)
        }
    }
    private fun persist(state:Json) {
        val sealed=Cipher.getInstance("AES/GCM/NoPadding").run {
            init(Cipher.ENCRYPT_MODE,key())
            updateAAD(COLLECTION.toByteArray())
            iv.b64()+"."+doFinal(state.toString().toByteArray()).b64()
        }
        check(prefs.edit().putString(COLLECTION,sealed).remove("session").remove("queue")
            .remove("queue_error").remove("sync_notice").commit())
    }
    private fun state():Json {
        val raw=read(COLLECTION)
        if(raw.isNotEmpty()) return Json(raw)
        val old=Json(read("session","{}"))
        val all=JSONArray()
        if(old.has("token")) all.put(old.put("_id",uuid()).put("_queue",JSONArray(read("queue","[]")))
            .put("_warning",read("queue_error")).put("_sync",read("sync_notice")))
        return json("active" to old.uid,"profiles" to all).also(::persist)
    }
    fun snapshot()=synchronized(lock){state()}
    fun profiles()=snapshot().rows("profiles")
    fun get(id:String)=profiles().firstOrNull{ it.uid==id } ?: throw Failure(401)
    private fun <T> edit(block:(Json)->T)=synchronized(lock) {
        val state=state()
        block(state).also { persist(state) }
    }
    fun select(id:String)=edit { s ->
        require(s.rows("profiles").any { it.uid==id && it.has("token") && !it.has("_parent") })
        s.put("active",id)
    }
    fun disconnect(id:String)=edit { s ->
        require(id==s.getString("active"))
        val (remove,keep)=s.rows("profiles").partition { it.uid==id || it.str("_parent")==id }
        if(remove.any { it.getJSONArray("_queue").length()>0 }) throw Failure(423)
        s.put("profiles",JSONArray(keep)).put("active",keep.firstOrNull{!it.has("_parent")}?.uid.orEmpty())
    }
    fun quarantine(id:String)=edit { s ->
        require(id.isNotEmpty() && id==s.str("active"))
        val (remove,keep)=s.rows("profiles").partition { it.uid==id || it.str("_parent")==id }
        if(remove.none(::canArchive)) throw Failure(409)
        val held=s.optJSONArray("_held") ?: JSONArray()
        for(row in remove) {
            val queue=row.getJSONArray("_queue")
            if(queue.length()>0) held.put(json("project" to row.optString("project","dbot"),
                "host" to row.str("host"),"events" to queue,"heldAt" to System.currentTimeMillis()))
        }
        // Never bind these events to another credential, even for the same suffix.
        s.put("_held",held).put("profiles",JSONArray(keep)).put("active",keep.firstOrNull{!it.has("_parent")}?.uid.orEmpty())
    }
    fun requestId(link:Link):String=edit { s ->
        if(s.rows("profiles").size>=20) throw Failure(409)
        val tag=(link.host+"#"+link.code).toByteArray().digest()
        if(s.str("_pairTag")!=tag) {
            val id=ByteArray(32).also { java.security.SecureRandom().nextBytes(it) }.digest()
            s.put("_pairTag",tag).put("_pairRequest",id)
        }
        s.getString("_pairRequest")
    }
    fun checkConnection(p:Json,host:String,rows:List<Json> = profiles()) {
        val role=p.str("role")
        require(rows.size<20 && role in setOf("review","device"))
        require(p.optString("project","dbot") in setOf("dbot","dlicence"))
        require(p.keys().asSequence().none{it.startsWith("_")})
        if(role=="device"){
            val account=p.getJSONObject("account")
            val suffix=account.str("suffix")
            require(suffix.matches(Regex("[0-9]{4}")))
            for(other in rows.filter{it.str("role")=="device"}) {
                val a=other.getJSONObject("account")
                if(a.str("suffix")!=suffix) continue
                if(BankParser.conflicts(host,p.optString("project","dbot"),account,other.str("host"),
                        other.optString("project","dbot"),a) || a.has("bank_id") || account.has("bank_id") ||
                    a.optString("source_kind","bank_notification")==account.optString("source_kind","bank_notification") ||
                    a.str("sms_package").isNotEmpty() || account.str("sms_package").isNotEmpty()) throw Failure(409)
            }
        } else if(rows.any{it.str("host")==host && it.str("role")=="review"}) throw Failure(409)
    }
    fun connect(p:Json,host:String)=edit { s ->
        require(p.str("token").matches(Regex("[A-Za-z0-9_-]{43}")))
        checkConnection(p,host,s.rows("profiles"))
        s.remove("_pairTag")
        s.remove("_pairRequest")
        p.put("host",host).put("_id",uuid()).put("_queue",JSONArray())
        s.getJSONArray("profiles").put(p)
        s.put("active",p.uid)
    }
    fun checkCard(owner:Json,card:Long,suffix:String,rows:List<Json> = profiles()) {
        require(card>0 && suffix.matches(Regex("[0-9]{4}")) && owner.str("role")=="review" && owner.str("project")=="dbot")
        val same=rows.filter{it.optJSONObject("account")?.str("suffix")==suffix}
        if(same.any{it.str("_parent")!=owner.uid || it.getJSONObject("account").optLong("card_id")!=card} ||
            same.isEmpty() && rows.size>=20) throw Failure(409)
    }
    fun attach(owner:Json,card:Long,suffix:String,bank:String,reply:Json):String=edit { s ->
        val account=reply.getJSONObject("account")
        val rows=s.rows("profiles")
        checkCard(owner,card,suffix,rows)
        val receiver=reply.getLong("receiver")
        require(owner.uid==s.str("active") && rows.any{it.uid==owner.uid && it.str("token")==owner.str("token")} &&
            receiver>0 && account.getLong("card_id")==card && account.str("bank_id")==bank &&
            BankParser.known(bank) && account.str("suffix")==suffix && account.optBoolean("manual_only"))
        val child=rows.firstOrNull{ it.str("_parent")==owner.uid && it.getJSONObject("account").optLong("card_id")==card }
        if(child!=null) {
            require(child.getLong("_receiver")==receiver && child.getJSONObject("account").str("bank_id")==bank)
            child.put("account",account)
            child.uid
        } else {
            val id=uuid()
            s.getJSONArray("profiles").put(json("_id" to id,"_parent" to owner.uid,"_receiver" to receiver,
                "host" to owner.getString("host"),"token" to owner.getString("token"),"project" to "dbot",
                "role" to "device","account" to account,"timezone" to reply.getString("timezone"),"_queue" to JSONArray()))
            id
        }
    }
    private fun change(profile:Json,block:(Json)->Unit)=edit { s ->
        val current=s.rows("profiles").singleOrNull{ it.uid==profile.uid && it.getString("token")==profile.getString("token") }
            ?: throw Failure(401)
        block(current)
    }
    fun sources(p:Json,sources:JSONArray)=change(p){it.getJSONObject("account").put("sources",sources)}
    fun append(p:Json,event:Json):Boolean {
        var queued=false
        change(p) { queued=enqueueEvent(it,event,System.currentTimeMillis()) }
        return queued
    }
    fun record(p:Json,id:String,result:Outcome)=change(p) { row ->
        settle(row,id,result,System.currentTimeMillis())
    }
    fun poll(p:Json,ok:Boolean)=change(p) { row ->
        val at=System.currentTimeMillis()
        row.put("_pollAt",at).put("_pollOk",ok)
        if(ok) row.put("_lastSuccess",at)
    }
    fun notice(p:Json,reason:String)=change(p){row ->
        row.put("_sync",reason)
        if(reason=="retry") {
            val failures=row.optInt("_failures")
            row.put("_retryAt",System.currentTimeMillis()+retryDelay(failures)).put("_failures",minOf(6,failures+1))
        }
    }
}
