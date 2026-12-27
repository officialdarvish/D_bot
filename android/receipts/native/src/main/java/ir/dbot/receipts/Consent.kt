package ir.dbot.receipts

import android.content.Context
import javax.net.ssl.HttpsURLConnection

internal enum class Channel { SMS, LISTENER }
internal fun channel(pkg:String)=if(pkg==DIRECT) Channel.SMS else Channel.LISTENER
internal fun canProcess(role:String,since:Long,granted:Boolean,posted:Long)=
    role=="device" && granted && since>0 && posted>=since

/** Local opt-in belongs to an opaque receiver ID, never the active tab or a shared host. */
internal object Consent {
    private fun prefs(ctx:Context)=ctx.getSharedPreferences("receiver_consent_v1",Context.MODE_PRIVATE)
    private fun key(id:String,type:Channel)=type.name+"_"+id
    private fun granted(ctx:Context,type:Channel)=if(type==Channel.SMS) ctx.hasSms() else ctx.hasListener()
    private val flights=mutableMapOf<String,HttpsURLConnection>()

    @Synchronized fun set(ctx:Context,id:String,type:Channel,enabled:Boolean):Boolean {
        if(id.isBlank() || (enabled && !granted(ctx,type)))return false
        val k=key(id,type)
        val edit=prefs(ctx).edit()
        if(enabled)edit.putLong(k,System.currentTimeMillis())
        else {
            edit.remove(k)
            Discovery.cancel()
            flights.remove(k)?.let { connection -> Thread { runCatching { connection.disconnect() } }.start() }
        }
        return edit.commit()
    }

    /** Android grants are app-wide. A lost grant invalidates every local opt-in of that type. */
    @Synchronized fun reconcile(ctx:Context) {
        // An unavailable diagnostic must pause processing, not erase saved consent.
        val sms=ctx.smsAccess()
        for(type in Channel.entries) {
            val revoked=if(type==Channel.SMS) !sms.granted && sms.reason()!=AccessReason.CHECK_UNAVAILABLE
                else ctx.listenerGrant()==false
            if(!revoked)continue
            val prefix=type.name+"_"
            prefs(ctx).all.keys.filter{it.startsWith(prefix)}.forEach { set(ctx,it.removePrefix(prefix),type,false) }
        }
    }

    @Synchronized fun active(ctx:Context,id:String,type:Channel,posted:Long=Long.MAX_VALUE,role:String="device"):Boolean {
        val since=prefs(ctx).getLong(key(id,type),0)
        if(since==0L || id.isBlank()) return false
        val allowed=granted(ctx,type)
        if(!allowed) reconcile(ctx)
        return canProcess(role,since,allowed,posted)
    }
    fun allows(ctx:Context,p:Json,pkg:String,posted:Long=Long.MAX_VALUE)=
        active(ctx,p.uid,channel(pkg),posted,p.str("role"))
    @Synchronized fun append(ctx:Context,v:Vault,p:Json,event:Json,posted:Long):Boolean? {
        if(!allows(ctx,p,event.str("source_package"),posted))return null
        return v.append(p,event)
    }
    @Synchronized fun track(ctx:Context,p:Json,pkg:String,connection:HttpsURLConnection) {
        if(!allows(ctx,p,pkg))throw java.io.IOException()
        flights[key(p.uid,channel(pkg))]=connection
    }
    @Synchronized fun finish(id:String,pkg:String) { flights.remove(key(id,channel(pkg))) }
}
