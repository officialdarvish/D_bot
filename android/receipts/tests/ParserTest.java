package ir.dbot.receipts;

import java.time.ZoneId;
import org.json.JSONObject;

public final class ParserTest {
    private static JSONObject parse(String input) throws Exception {
        return NotificationParser.parse("bank.fixture", input, "4821", ZoneId.of("Asia/Tehran"));
    }

    public static void main(String[] args) throws Exception {
        String body = "واریز موفق\n۳٬۸۵۰٬۰۰۰ ریال\nکارت مقصد: ۹۹۹۹-۹۹۹۹-۹۹۹۹-۴۸۲۱\n۱۴۰۵/۰۹/۲۳ ۱۰:۰۲\nکد پیگیری: ۱۲۳۴۵۶";
        JSONObject data = parse(body);
        assert data != null && data.getLong("amount_irt") == 385000;
        assert data.getString("transaction_at").equals("2026-12-14T06:32:00Z");
        assert data.getString("suffix").equals("4821") && data.getString("reference").length() == 64;
        assert !data.toString().contains("9999-9999") && !data.toString().contains("۱۲۳۴۵۶");
        for (String bad : new String[]{"برداشت","آزمایشی","رمز","OTP","کد ورود","ناموفق","لغو","debit","test","کد پیگیری: ۹۹۹۹۹۹"}) {
            assert parse(body + "\n" + bad) == null : bad;
        }
        assert parse(body.replace("۱۰:۰۲","")) == null;
        assert parse(body.replace("۴۸۲۱","۴۸۲۲")) == null;
        assert parse(body.replace("٬۰۰۰","٬۰۰۱")) == null;
        assert parse("credit 385,000 toman\ndestination: 4821\n2026-12-14 10:02").getLong("amount_irt") == 385000;
        assert parse("واریز ٣٨٥٠٠٠ تومان\nمقصد: ٤٨٢١\n٢٠٢٦/١٢/١٤ ١٠:٠٢").getLong("amount_irt") == 385000;
        System.out.println("PASS: credit, privacy, currency, dates, source conflicts and rejected notifications");
    }
}
