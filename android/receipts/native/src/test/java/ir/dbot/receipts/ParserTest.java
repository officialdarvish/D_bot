package ir.dbot.receipts;

import java.time.ZoneId;
import org.json.JSONObject;

public final class ParserTest {
    private static JSONObject parse(String input) throws Exception {
        return NotificationParser.parse("bank.fixture", input, "4821", ZoneId.of("Asia/Tehran"));
    }

    @org.junit.Test public void baseline() throws Exception {
        String body = "واریز موفق\n۳٬۸۵۰٬۰۰۰ ریال\nکارت مقصد: ۹۹۹۹-۹۹۹۹-۹۹۹۹-۴۸۲۱\n۱۴۰۵/۰۹/۲۳ ۱۰:۰۲\nکد پیگیری: ۱۲۳۴۵۶";
        JSONObject data = parse(body);
        assert data != null && data.getLong("amount_irt") == 385000;
        assert data.getString("destination_proof").matches("[a-f0-9]{64}");
        assert !data.toString().contains("9999999999994821");
        assert !parse(body.replace("۹۹۹۹-۹۹۹۹-۹۹۹۹-","")).has("destination_proof");
        JSONObject sms = BankParser.event("saman","android.telephony.sms",body,"4821",ZoneId.of("Asia/Tehran"));
        JSONObject app = BankParser.event("saman","com.samanpr.blu",body,"4821",ZoneId.of("Asia/Tehran"));
        assert sms.getString("reference").equals(app.getString("reference"));
        assert !sms.getString("event_id").equals(app.getString("event_id"));
        assert parse(body.replace("واریز موفق","واریز انجام نشد"))==null;
        assert data.getString("transaction_at").equals("2026-12-14T06:32:00Z");
        assert data.getString("suffix").equals("4821") && data.getString("reference").length() == 64;
        assert parse(body.replace("کد پیگیری", "شناسه رهگیری")).getString("reference").equals(data.getString("reference"));
        assert !data.toString().contains("9999-9999") && !data.toString().contains("۱۲۳۴۵۶");
        for (String bad : new String[]{"برداشت","آزمایشی","رمز","OTP","کد ورود","ناموفق","لغو","debit","test","کد پیگیری: ۹۹۹۹۹۹"}) {
            assert parse(body + "\n" + bad) == null : bad;
        }
        assert parse(body.replace("۱۰:۰۲","")) == null;
        assert parse(body.replace("۴۸۲۱","۴۸۲۲")) == null;
        assert parse(body.replace("٬۰۰۰","٬۰۰۱")) == null;
        assert parse("credit 385,000 toman\ndestination: 4821\n2026-12-14 10:02").getLong("amount_irt") == 385000;
        assert parse("واریز ٣٨٥٠٠٠ تومان\nمقصد: ٤٨٢١\n٢٠٢٦/١٢/١٤ ١٠:٠٢").getLong("amount_irt") == 385000;
        String generic="credit +385,000 toman\ndestination: 999999******4821\n20261214 10:02\ntracking: 123456";
        assert parse(generic).getString("transaction_at").equals(data.getString("transaction_at"));
        assert parse(generic.replace("20261214","14050923")).getLong("amount_irt")==385000;
        assert parse(generic.replace("385,000 toman","٣٬٨٥٠٬٠٠٠+ IRR")).getLong("amount_irt")==385000;
        for (String bad : new String[]{"واریز مجدد","رمز پویا","کد امنیتی","برداشت","خرید","برداشت وجه","انتقال داخلی","برگشت",
                "استرداد","https://example.org","تسویه","مانده 1000 ریال","tracking: 000000","destination 4821","OTP","promo","تخفیف","-123 IRR"}) {
            assert parse(generic+"\n"+bad)==null : bad;
        }
        for(String bad:new String[]{"-385000 toman","385,00 toman","385000","385000- IRR","385001 IRR","385000 تومان-"})
            assert parse(generic.replace("+385,000 toman",bad))==null : bad;
        for(String bad:new String[]{"20261314","14051307","20260229","260112","14051232"})
            assert parse(generic.replace("20261214",bad))==null : bad;
        assert parse("مانده ۲۰۰۰۰ ریال")==null;
        ZoneId zone=ZoneId.of("Asia/Tehran");
        assert BankParser.event("saman","sms.fixture",generic,"4821",zone)!=null;
        assert BankParser.event("saman","sms.fixture",generic.split("tracking")[0],"4821",zone)==null;
        assert BankParser.event("other","sms.fixture",generic,"4821",zone)==null;
        assert BankParser.candidate("saderat","پایا: ۱۲۰,۰۰۰+ حساب: ****");
        assert !BankParser.candidate("saderat","پایا: ۱۲۰,۰۰۰+ حساب: ****\nرمز پویا");
        assert !BankParser.candidate("sepah","پایا: ۱۲۰,۰۰۰+ حساب: ****");
        assert BankParser.senderHint("۰۹۹۹۹۲۰۰۰۰").equals("0999920000");
        assert !BankParser.senderHint("+98999920000").equals("0999920000");
        JSONObject card=new JSONObject().put("card_id",1).put("suffix","4821");
        assert BankParser.conflicts("a","dbot",card,"b","dbot",card);
        assert BankParser.conflicts("a","dbot",card,"a","dlicence",card);
        assert !BankParser.conflicts("a","dbot",card,"a","dbot",card);
        System.out.println("PASS: credit, privacy, currency, dates, source conflicts and rejected notifications");
    }
}
