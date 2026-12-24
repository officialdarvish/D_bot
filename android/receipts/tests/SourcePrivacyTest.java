package ir.dbot.receipts;
import org.json.*;

// JVM test with org.json before android.jar on the runtime classpath.
public class SourcePrivacyTest {
    public static void main(String[] args) throws Exception {
        JSONObject source=new JSONObject().put("app_package","bank").put("notification_title","credit").put("valid_until",100);
        JSONObject account=new JSONObject().put("bank_id","example").put("sources",new JSONArray().put(source));
        JSONObject profile=new JSONObject().put("_id","test").put("role","device").put("account",account);
        JSONArray rows=new JSONArray().put(profile);
        assert DepositListener.eligible(rows,"bank","credit",99);
        assert !DepositListener.eligible(rows,"other","credit",99);
        assert !DepositListener.eligible(rows,"bank","other",99);
        assert !DepositListener.eligible(rows,"bank","credit",100);
        profile.put("role","review");
        assert !DepositListener.eligible(rows,"bank","credit",99);
        System.out.println("PASS: notification prefilter");
    }
}
