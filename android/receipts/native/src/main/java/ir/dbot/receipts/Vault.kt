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

/** B33 wire/storage contract. The encrypted collection is the sole durable state. */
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
    fun connect(p:Json,host:String)=edit { s ->
        val rows=s.rows("profiles")
        val role=p.str("role")
        require(rows.size<20 && role in setOf("review","device") && p.str("token").matches(Regex("[A-Za-z0-9_-]{43}")))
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
        change(p) {
            val queue=it.getJSONArray("_queue")
            if(queue.length()>=500) {
                it.put("_warning","full").put("_unaccepted",it.optInt("_unaccepted")+1)
            }
            else { queue.put(event); queued=true }
        }
        return queued
    }
    fun ack(p:Json,id:String,invalid:Boolean)=change(p) { row ->
        row.put("_queue",JSONArray(row.rows("_queue").filterNot{it.str("event_id")==id})).put("_sync","")
        if(invalid) row.put("_warning","invalid_event").put("_invalid",row.optInt("_invalid")+1)
        else row.put("_lastUpload",System.currentTimeMillis())
        if(row.str("_warning")=="full" && row.rows("_queue").size<450) row.remove("_warning")
    }
    fun notice(p:Json,reason:String)=change(p){it.put("_sync",reason)}
}
