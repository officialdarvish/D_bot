package ir.dbot.receipts

import org.json.JSONArray
import org.junit.Assert.*
import org.junit.Test
import java.time.ZoneId

class ContractTest {
    private val source=json("app_package" to DIRECT,"notification_title" to "09999987641",
        "source_kind" to "bank_sms","registry_version" to 1,"bank_id" to "saman",
        "approval_status" to "manual_only","valid_until" to 123,"signing_cert" to "")
    private val p=json("role" to "device","account" to json("bank_id" to "saman","sources" to JSONArray().put(source)))
    @Test fun summaryHonoursRoutingAndNeverCrossesProfiles() {
        assertEquals(setOf(Channel.SMS),receiverChannels(p,122,null){""})
        assertTrue(receiverChannels(p,123,null){""}.isEmpty())
        source.put("app_package","com.samanpr.blu").put("source_kind","bank_notification")
            .put("signing_cert","a".repeat(64))
        assertTrue(receiverChannels(p,122,null){""}.isEmpty())
        assertEquals(setOf(Channel.LISTENER),receiverChannels(p,122,null){"a".repeat(64)})
        p.put("role","review")
        assertTrue(receiverChannels(p,122,null){"a".repeat(64)}.isEmpty())
        val owner=Profile("r","dbot","example.test","",false,"")
        val device=owner.copy(id="d",parent="r",device=true)
        assertTrue(device.belongsTo(owner))
        assertFalse(device.belongsTo(owner.copy(id="other")))
        assertFalse(device.belongsTo(owner.copy(host="other.test")))
        assertFalse(device.belongsTo(owner.copy(project="dlicence")))
    }
    @Test fun noWildcardOrExpired() {
        assertEquals("bank_sms",Routing.source(p,DIRECT,"09999987641","",null,122))
        assertNull(Routing.source(p,DIRECT,"09999987642","",null,122))
        assertNull(Routing.source(p,DIRECT,"09999987641","",null,123))
        assertNull(Routing.source(p,"unknown","09999987641","",null,122))
        p.put("role","review")
        assertNull(Routing.source(p,DIRECT,"09999987641","",null,122))
    }
    @Test fun notificationPin() {
        source.put("app_package","com.samanpr.blu").put("notification_title","sample")
            .put("signing_cert","a".repeat(64)).put("source_kind","bank_notification")
        assertNull(Routing.source(p,"com.samanpr.blu","sample","",null,122))
        assertEquals("bank_notification",Routing.source(p,"com.samanpr.blu","sample","a".repeat(64),null,122))
    }
    @Test fun isolated() {
        val owner=json("_id" to "owner","project" to "dbot","host" to "https://example.org","token" to "fake","role" to "review")
        val child=Json(owner.toString()).put("_id","child").put("_parent","owner").put("role","device")
        val rows=listOf(owner,child)
        assertSame(child,target(rows,"owner","child"))
        for(key in listOf("project","host","token","_parent")){
            val other=Json(child.toString()).put(key,"invalid")
            assertThrows(Failure::class.java){target(listOf(owner,other),"owner","child")}
        }
        assertThrows(Failure::class.java){target(rows,"child","")}
    }
    @Test fun pair() {
        val path="/api/receipts/v1/pair#"+"a".repeat(32)
        assertEquals("https://example.org",Link("https://example.org"+path).host)
        for(bad in listOf("http://example.org","https://user@example.org","https://example.org/path",
            "https://example.org?x="))assertThrows(Exception::class.java){Link(bad+path)}
    }
    @Test fun filterBeforeTitle() {
        val a=p.getJSONObject("account")
        assertTrue(Routing.eligible(a,DIRECT,"",122))
        assertFalse(Routing.eligible(a,"unrelated","",122))
        assertFalse(Routing.eligible(a,DIRECT,"",123))
        a.put("registry_version",2)
        assertNull(Routing.source(p,DIRECT,"09999987641","",null,122))
    }
    @Test fun boundedQueuePreservesHistory() {
        val row=json("_queue" to JSONArray())
        repeat(500) { assertTrue(enqueueEvent(row,json("event_id" to it),it.toLong())) }
        assertFalse(enqueueEvent(row,Json(),501L))
        val saved=Json(row.toString())
        assertFalse(enqueueEvent(saved,Json(),502L))
        assertEquals(500,saved.rows("_queue").size)
        assertEquals(0,saved.rows("_queue").first().getInt("event_id"))
        assertEquals(2,saved.getInt("_unaccepted"))
        assertEquals(501L,saved.getLong("_missedFrom"))
        assertEquals(502L,saved.getLong("_missedUntil"))
    }
    @Test fun previewIsNotTrust() {
        assertTrue(BankParser.supportsPreview("saman",1))
        assertFalse(BankParser.supportsPreview("saman",2))
        assertFalse(BankParser.supportsPreview("unknown",1))
        source.put("template_version",2)
        assertNull(Routing.source(p,DIRECT,"09999987641","",null,122))
    }
    @Test fun strictEvidence() {
        val zone=ZoneId.of("Asia/Tehran")
        val raw="واریز ۱۲۰٬۰۰۰ ریال\nمقصد: ۴۸۲۱\n20261214 10:02\ntracking: 123456"
        fun parse(text:String)=BankParser.event("saman",DIRECT,text,"4821",zone)
        assertEquals(12000L,parse(raw)!!.getLong("amount_irt"))
        assertEquals(12000L,parse(raw.replace("۱۲۰٬۰۰۰ ریال","١٢٬٠٠٠ تومان"))!!.getLong("amount_irt"))
        for(prefix in listOf("OTP","برگشت","برداشت","انتقال داخلی","رمز پویا"))assertNull(parse(prefix+" "+raw))
        assertNull(parse(raw.substringBefore("tracking")))
        assertNull(parse(raw.replace("۴۸۲۱","۴۸۲۲")))
    }
    @Test fun decisions() {
        assertEquals(Outcome.RETRY,outcome(Json(),null))
        assertEquals(Outcome.ACK,outcome(json("accepted" to true,"new" to false),null))
        for(code in listOf(429,500,503))assertEquals(Outcome.RETRY,outcome(null,Failure(code)))
        assertEquals(Outcome.REFRESH,outcome(null,Failure(403,"revoked")))
        for(code in listOf(400,409,413,415,422))assertEquals(Outcome.INVALID,outcome(null,Failure(code)))
    }
    @Test fun bothSources() {
        val raw="credit 12000 toman\ndestination: 4821\n20261214 10:02\ntracking: 123456"
        val events=listOf(DIRECT,"com.samanpr.blu").map{BankParser.event("saman",it,raw,"4821",ZoneId.of("Asia/Tehran"))!!}
        assertEquals(events[0].str("reference"),events[1].str("reference"))
        assertNotEquals(events[0].str("event_id"),events[1].str("event_id"))
        assertFalse(events.any{it.toString().contains("123456")})
    }
    @Test fun pageAndId() {
        assertEquals("/orders?today=false&offset=50&status=review&order_id=21",
            orderQuery(Screen(page=Page.ORDERS,offset=50,filter="review",search="21")))
        assertThrows(IllegalArgumentException::class.java){safeId("1/approve")}
    }
}
