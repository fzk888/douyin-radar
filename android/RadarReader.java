import java.io.*;
import java.lang.reflect.Method;
import java.nio.file.Files;

/** Reads only the active Mall accessibility tree under the user's USB debugging session. */
public final class RadarReader {
    public static void main(String[] args) throws Exception {
        int width = Integer.parseInt(args[0]), height = Integer.parseInt(args[1]);
        Class<?> shell = Class.forName("com.android.uiautomator.core.UiAutomationShellWrapper");
        Class<?> node = Class.forName("android.view.accessibility.AccessibilityNodeInfo");
        Class<?> dumper = Class.forName("com.android.uiautomator.core.AccessibilityNodeInfoDumper");
        Object session = shell.getDeclaredConstructor().newInstance();
        File snapshot = File.createTempFile("douyin-radar-", ".xml", new File("/data/local/tmp"));
        shell.getMethod("connect").invoke(session);
        try {
            shell.getMethod("setCompressedLayoutHierarchy", boolean.class).invoke(session, false);
            Object ui = shell.getMethod("getUiAutomation").invoke(session);
            Method active = Class.forName("android.app.UiAutomation").getMethod("getRootInActiveWindow");
            Method dump = dumper.getMethod("dumpWindowToFile",node,File.class,int.class,int.class,int.class);
            BufferedReader input = new BufferedReader(new InputStreamReader(System.in, "UTF-8"));
            System.out.println("READY");
            while ("read".equals(input.readLine())) {
                Object root = active.invoke(ui);
                if (root == null || !"com.ss.android.ugc.livelite".equals(String.valueOf(node.getMethod("getPackageName").invoke(root)))) {
                    System.out.println("UNAVAILABLE");
                    continue;
                }
                dump.invoke(null,root,snapshot,0,width,height);
                byte[] xml = Files.readAllBytes(snapshot.toPath());
                System.out.println("XML " + xml.length);
                System.out.write(xml);
                System.out.flush();
            }
        } finally {
            snapshot.delete();
            shell.getMethod("disconnect").invoke(session);
        }
    }
}
