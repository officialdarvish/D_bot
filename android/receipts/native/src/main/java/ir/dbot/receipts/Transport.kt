package ir.dbot.receipts

import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.net.URI
import java.net.URL
import java.security.*
import java.security.spec.ECGenParameterSpec
import java.util.UUID
import java.io.ByteArrayOutputStream
import javax.net.ssl.HttpsURLConnection
import org.json.JSONObject
import org.json.JSONArray

internal typealias Json = JSONObject
internal fun json(vararg entries: Pair<String, Any?>) = Json().apply {
    entries.forEach { (key, value) -> put(key, value) }
}
internal fun JSONArray.rows() = List(length()) { getJSONObject(it) }
internal fun Json.rows(key: String) = optJSONArray(key)?.rows().orEmpty()
internal fun Json.str(key: String) = if (isNull(key)) "" else optString(key)
internal val Json.uid get() = str("_id")
internal fun ByteArray.digest() = MessageDigest.getInstance("SHA-256").digest(this)
    .joinToString("") { "%02x".format(java.util.Locale.ROOT,it.toInt() and 255) }
internal fun ByteArray.b64() = Base64.encodeToString(this, Base64.NO_WRAP)
internal fun uuid() = UUID.randomUUID().toString()

internal object DeviceProof {
    @Synchronized
    fun sign(c: HttpsURLConnection, host: String, credential: String, method: String, path: String, body: ByteArray) {
        val alias = "dbot.device." + host.toByteArray().digest()
        val keys = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        if (!keys.containsAlias(alias)) {
            KeyPairGenerator.getInstance("EC","AndroidKeyStore").apply {
                initialize(KeyGenParameterSpec.Builder(alias,KeyProperties.PURPOSE_SIGN)
                    .setAlgorithmParameterSpec(ECGenParameterSpec("secp256r1"))
                    .setDigests(KeyProperties.DIGEST_SHA256).build())
                generateKeyPair()
            }
        }
        val time = (System.currentTimeMillis()/1000).toString()
        val nonce = uuid().replace("-","")
        val message = listOf("dbot-apk-v1",method,path,time,nonce,credential.toByteArray().digest(),body.digest()).joinToString("\n")
        val signature = Signature.getInstance("SHA256withECDSA").run {
            initSign(keys.getKey(alias,null) as PrivateKey)
            update(message.toByteArray())
            sign()
        }
        c.setRequestProperty("X-Apk-Key",keys.getCertificate(alias).publicKey.encoded.b64())
        c.setRequestProperty("X-Apk-Time",time)
        c.setRequestProperty("X-Apk-Nonce",nonce)
        c.setRequestProperty("X-Apk-Signature",signature.b64())
    }
}

internal fun origin(input: String): String {
    val u = URI(input.trim())
    require(u.scheme=="https" && u.host!=null && u.rawUserInfo==null && u.rawQuery==null &&
        u.fragment==null && u.path in setOf("","/") && (u.port==-1 || u.port in 1..65535))
    return URI("https", null,u.host,u.port,null,null,null).toASCIIString()
}

internal class Link(value: String) {
    val host: String
    val code: String
    init {
        if (value.startsWith("https://")) {
            val u = URI(value)
            require(u.rawPath=="/api/receipts/v1/pair" && u.rawQuery==null)
            host=origin("https://"+u.rawAuthority)
            code=requireNotNull(u.rawFragment)
        } else {
            val parts=value.split('.')
            require(parts.size==3 && parts.first()=="dbot1" && parts[1].matches(Regex("[A-Za-z0-9_-]{1,360}")))
            val flags=Base64.URL_SAFE or Base64.NO_PADDING or Base64.NO_WRAP
            val bytes=Base64.decode(parts[1],flags)
            require(Base64.encodeToString(bytes,flags)==parts[1])
            host=origin(String(bytes,Charsets.US_ASCII))
            code=parts[2]
        }
        require(code.matches(Regex("[A-Za-z0-9_-]{32}")))
    }
}

internal class Failure(val status: Int, val license: String="",val duplicate: Boolean=false): Exception()
internal object Panel {
    fun request(host:String, token:String, method:String, path:String, data:Json?=null, requestId:String="", preview:Boolean=false,
        beforeSend:((HttpsURLConnection)->Unit)?=null):Json {
        val image=path.endsWith("/image")
        val c=URL(origin(host)+"/api/receipts/v1"+path).openConnection() as HttpsURLConnection
        try {
            c.instanceFollowRedirects=false
            c.useCaches=false
            c.connectTimeout=8000
            c.readTimeout=18000
            c.requestMethod=method
            c.setRequestProperty("Accept",if(image) "image/jpeg" else "application/json")
            if(path=="/pair" && requestId.isNotBlank()) {
                c.setRequestProperty("X-DBot-Pair-Request",requestId)
                if(preview) c.setRequestProperty("X-DBot-Pair-Check","1")
            }
            if(token.isNotBlank()) c.setRequestProperty("Authorization","Bearer $token")
            val body=data?.toString()?.toByteArray() ?: ByteArray(0)
            DeviceProof.sign(c,host,token.ifEmpty { data!!.getString("code") },method,path,body)
            if(data!=null) {
                c.setRequestProperty("Content-Type","application/json")
                c.setFixedLengthStreamingMode(body.size)
                c.doOutput=true
                beforeSend?.invoke(c)
                c.outputStream.use {
                    beforeSend?.invoke(c)
                    it.write(body)
                }
            }
            if(c.responseCode!=200) throw Failure(c.responseCode,c.getHeaderField("X-Receipt-License").orEmpty(),
                c.getHeaderField("X-Receipt-Conflict")=="duplicate")
            if(image && !"image/jpeg".equals(c.contentType,true)) throw Failure(422)
            val limit=if(image) 6*1024*1024 else 512*1024
            val out=ByteArrayOutputStream()
            c.inputStream.use { stream ->
                val buffer=ByteArray(8192)
                while(true) {
                    val count=stream.read(buffer)
                    if(count<0) break
                    if(count+out.size()>limit) throw Failure(413)
                    out.write(buffer,0,count)
                }
            }
            return if(image) json("bytes" to out.toByteArray()) else Json(out.toString("UTF-8"))
        } finally { c.disconnect() }
    }
}

internal fun Json.call(path:String, method:String="GET", body:Json?=null,
    beforeSend:((HttpsURLConnection)->Unit)?=null):Json {
    val route=if(has("_parent")) {
        require(path in setOf("/bank-sources","/signals"))
        path+"?receiver="+getLong("_receiver")
    } else path
    return Panel.request(getString("host"),getString("token"),method,route,body,beforeSend=beforeSend)
}
