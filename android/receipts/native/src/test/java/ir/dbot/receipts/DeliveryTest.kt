package ir.dbot.receipts

import java.time.ZoneId
import org.json.JSONArray
import org.junit.Assert.*
import org.junit.Test

class DeliveryTest {
    private fun row()=json("_queue" to JSONArray())
    private val body="credit 12000 toman\ndestination: 4821\n20261214 10:02\ntracking: 123456"
    private fun event(pkg:String=DIRECT)=BankParser.event("saman",pkg,body,"4821",ZoneId.of("Asia/Tehran"))!!
    @Test fun consentIsExplicitAndBounded() {
        assertFalse(canProcess("review",1,true,2))
        assertFalse(canProcess("device",0,true,2))
        assertFalse(canProcess("device",1,false,2))
        assertFalse(canProcess("device",3,true,2))
        assertTrue(canProcess("device",3,true,3))
        assertEquals(Channel.LISTENER,channel("com.samanpr.blu"))
        assertEquals(Channel.SMS,channel(DIRECT))
    }
    @Test fun sampledSourcesAreExactAndLocal() {
        val a=json("candidates" to JSONArray().put("09999987641"),
            "candidate_packages" to JSONArray().put("com.samanpr.blu"))
        assertTrue(candidateSource(a,true,"09999987641",""))
        assertFalse(candidateSource(a,true,"9999987641",""))
        assertFalse(candidateSource(a,false,"com.example.personal",""))
        assertFalse(candidateSource(a,false,"com.samanpr.blu.fake",""))
        assertTrue(candidateSource(a,false,"com.samanpr.blu",""))
        assertFalse(candidateSource(a,true,"09999987641","09999*"))
        assertTrue(candidateSource(a,true,"abc","abc"))
        assertFalse(candidateSource(a,true,"09999987641","abc"))
    }
    @Test fun replayAcrossRestartsAndChannels() {
        for(first in listOf(DIRECT,"com.samanpr.blu")) {
            val p=row()
            val one=event(first)
            assertTrue(enqueueEvent(p,one,1))
            val restored=Json(p.toString())
            assertFalse(enqueueEvent(restored,event(),2))
            assertFalse(enqueueEvent(restored,event("com.samanpr.blu"),2))
            assertEquals(1,restored.pending().size)
            assertFalse(restored.toString().contains("123456"))
            assertTrue(enqueueEvent(row(),event(),2))
            settle(restored,one.str("event_id"),Outcome.ACK,3)
            assertEquals(0,restored.pending().size)
            assertFalse(enqueueEvent(Json(restored.toString()),event(),4))
            assertTrue(enqueueEvent(restored,event().put("amount_irt",100L),4))
            assertTrue(enqueueEvent(restored,event(),86_400_004L))
        }
    }
    @Test fun queueRequiresExactAcknowledgement() {
        val p=row()
        val e=event()
        val id=e.str("event_id")
        assertTrue(enqueueEvent(p,e,1))
        val bad=listOf(Json(),json("accepted" to "true"),json("accepted" to false),
            json("accepted" to true,"event_id" to "other"))
        for(reply in bad) {
            val state=outcome(reply,null,id)
            assertEquals(Outcome.RETRY,state)
            settle(p,id,state,2)
        }
        for(status in listOf(401,403,429,500,502,503,504))settle(p,id,outcome(null,Failure(status),id),3)
        assertSame(e,p.pending().single())
        settle(p,"other",Outcome.ACK,4)
        assertSame(e,p.pending().single())
        settle(p,id,outcome(json("accepted" to true,"new" to false),null,id),5)
        assertTrue(p.rows("_queue").isEmpty())
    }
    @Test fun invalidPreservedWithoutStarvingNextEvent() {
        val p=row()
        val first=event()
        val next=event().put("reference","a".repeat(64))
        assertTrue(enqueueEvent(p,first,1))
        assertTrue(enqueueEvent(p,next,2))
        repeat(2){settle(p,first.str("event_id"),Outcome.INVALID,3)}
        val restored=Json(p.toString())
        assertEquals(1,restored.getInt("_invalid"))
        assertTrue(canArchive(restored))
        assertEquals(next.str("event_id"),restored.pending().single().str("event_id"))
        settle(restored,next.str("event_id"),Outcome.ACK,4)
        assertEquals(first.str("event_id"),restored.rows("_queue").single().str("event_id"))
        assertTrue(restored.pending().isEmpty())
    }
    @Test fun retryIsExponentialAndBounded() {
        assertEquals(15_000L,retryDelay(0))
        assertEquals(30_000L,retryDelay(1))
        assertEquals(900_000L,retryDelay(999))
        assertEquals(15*60*1000L,UPLOAD_PERIOD)
        assertEquals(8,BATCH_SIZE)
    }
    @Test fun noPrivateTextOrAuthenticationCode() {
        for(raw in listOf("سلام","OTP "+body,"رمز پویا "+body,"login code "+body,"کد فعال‌سازی "+body,body+"\nverification code",body+"\nwithdrawal",
            body+"\nhttps://invalid.example",body.replace("4821","1111"),body.substringBefore("tracking")))
            assertNull(BankParser.event("saman",DIRECT,raw,"4821",ZoneId.of("Asia/Tehran")))
    }
}
