#!/usr/bin/env bash
# JVM lifecycle simulation only. Android dispatch, Doze and OEM restrictions require device QA.
set -euo pipefail
java_dir="$(cd "$(dirname "$0")/../src/main/java/ir/dbot/receipts" && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"
mkdir -p android/{app/job,os,content}
cat > android/content/Context.java <<'JAVA'
package android.content;
public class Context {
    public final android.app.job.JobScheduler scheduler = new android.app.job.JobScheduler();
    public <T> T getSystemService(Class<T> type) { return type.cast(scheduler); }
    public String getPackageName() { return "ir.dbot.receipts"; }
}
JAVA
echo 'package android.content; public record ComponentName(Context app, Class<?> type) {}' > android/content/ComponentName.java
echo 'package android.content; public abstract class BroadcastReceiver { public abstract void onReceive(Context c, Intent i); }' > android/content/BroadcastReceiver.java
echo 'package android.content; public record Intent(String getAction) { public static final String ACTION_BOOT_COMPLETED="boot", ACTION_MY_PACKAGE_REPLACED="upgrade"; }' > android/content/Intent.java
echo 'package android.os; public class Looper { public static Looper getMainLooper(){return null;} }' > android/os/Looper.java
echo 'package android.os; public record Handler(Looper loop) { public static final java.util.concurrent.BlockingQueue<Runnable> tasks=new java.util.concurrent.LinkedBlockingQueue<>(); public void post(Runnable r){tasks.add(r);} }' > android/os/Handler.java
echo 'package android.app.job; public record JobParameters(int getJobId) {}' > android/app/job/JobParameters.java
cat > android/app/job/JobInfo.java <<'JAVA'
package android.app.job;
public record JobInfo(int id) {
    public static final int NETWORK_TYPE_ANY=1;
    public record Builder(int id, android.content.ComponentName service) {
        public Builder setPersisted(boolean b){assert b; return this;}
        public Builder setRequiredNetworkType(int type){assert type==1; return this;}
        public Builder setMinimumLatency(long ms){assert ms==300000; return this;}
        public JobInfo build(){return new JobInfo(id);}
    }
}
JAVA
cat > android/app/job/JobScheduler.java <<'JAVA'
package android.app.job;
public class JobScheduler {
    public static final int RESULT_SUCCESS=1;
    public boolean reject;
    public final java.util.Map<Integer,JobInfo> jobs=new java.util.HashMap<>();
    public JobInfo getPendingJob(int id){return jobs.get(id);}
    public int schedule(JobInfo info){
        if(reject) return 0;
        assert jobs.put(info.id(),info)==null;
        return RESULT_SUCCESS;
    }
}
JAVA
cat > android/app/job/JobService.java <<'JAVA'
package android.app.job;
public abstract class JobService extends android.content.Context {
    public int finished;
    public boolean retry;
    public abstract boolean onStartJob(JobParameters p);
    public abstract boolean onStopJob(JobParameters p);
    public void jobFinished(JobParameters p,boolean reschedule) {
        finished++; retry=reschedule;
        if(!retry) scheduler.jobs.remove(p.getJobId());
    }
}
JAVA
cat > Lifecycle.java <<'JAVA'
package ir.dbot.receipts;
import android.app.job.*;
import android.content.*;
import org.json.*;
class BankAccess {
    static final boolean ENABLED=true;
    static int calls;
    static void schedule(Context c){calls++;}
}
class Server {
    static int calls;
    static void send(String h,String t,String method,String path,Object body) throws java.io.IOException {
        assert method.equals("GET") && path.equals("/heartbeat");
        calls++;
        throw new java.io.IOException();
    }
}
class SecureStore {
    SecureStore(Context c){}
    static JSONArray rows=new JSONArray();
    JSONArray profiles(){return rows;}
}
public class Lifecycle {
    static Runnable callback() throws Exception {
        return android.os.Handler.tasks.poll(3,java.util.concurrent.TimeUnit.SECONDS);
    }
    public static void main(String[] args) throws Exception {
        HeartbeatJob job=new HeartbeatJob();
        RestoreJobs receiver=new RestoreJobs();
        receiver.onReceive(job,new Intent("unknown"));
        assert BankAccess.calls==0 && job.scheduler.jobs.isEmpty();
        receiver.onReceive(job,new Intent("boot"));
        receiver.onReceive(job,new Intent("upgrade"));
        assert BankAccess.calls==2 && job.scheduler.jobs.size()==1;
        SecureStore.rows.put(new JSONObject().put("project","dbot").put("_parent","a"))
            .put(new JSONObject().put("project","dbot").put("host","test").put("token","test"));
        for(int id:new int[]{5814,5815}) {
            job.onStartJob(new JobParameters(id));
            callback().run();
            assert !job.retry && job.scheduler.jobs.size()==1 && !job.scheduler.jobs.containsKey(id);
        }
        assert Server.calls==2;
        job.scheduler.reject=true;
        job.onStartJob(new JobParameters(5814));
        callback().run();
        assert job.retry;
        JobParameters p=new JobParameters(5814);
        job.onStartJob(p);
        Runnable late=callback();
        assert job.onStopJob(p);
        late.run();
        assert job.finished==3;
        SecureStore.rows=new JSONArray();
        job.onStartJob(new JobParameters(5814));
        callback().run();
        assert !job.retry && job.scheduler.jobs.isEmpty();
        System.out.println("PASS: restore, repeated delivery, offline heartbeat, rejected scheduling, stop, unpaired");
    }
}
JAVA
javac --release 17 -cp "${JSON_JAR:?absolute path to org.json jar}" -d . android/{app/job,os,content}/*.java Lifecycle.java "$java_dir"/{RestoreJobs,HeartbeatJob}.java
java -ea -cp ".:$JSON_JAR" ir.dbot.receipts.Lifecycle
