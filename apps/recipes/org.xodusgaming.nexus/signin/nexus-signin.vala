// The window Nexus Launcher signs in to Microsoft with. Upstream drives a Chromium or Firefox installed on the system,
// which a Flatpak cannot; this is the same narrow browser on WebKitGTK, told what to do by the launcher
// (native-signin.patch) with one JSON object per line on stdin, answering on stdout. It knows nothing of the sign-in
// itself: the script put into the page and what is run in it come from the launcher.
//
// in:  {"type":"open","leg":1,"url":"https://…","headers":{…},"script":"…"}   load a page; `script` may call CHANNEL(string)
//      {"type":"eval","leg":1,"origin":"https://…","script":"…"}              run in the top frame if it is still there
//      {"type":"close","leg":1}                                               stop listening to that page
// out: {"type":"message","leg":1,"origin":"https://…","payload":"…"}          what the page passed to CHANNEL
//
// Cookies and storage are in memory and shared by the legs of one sign-in. EOF on stdin, or closing the window, ends it.

private const string[] HOSTS = {
    "login.live.com", "account.live.com", "login.microsoftonline.com", "login.microsoft.com", "account.microsoft.com",
    "sisu.xboxlive.com"
};
// What the launcher's previous sign-in window used, which Microsoft's page serves the app flow to
private const string USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; MSAppHost/3.0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/70.0.3538.102 Safari/537.36 Edge/18.26100";
private const size_t PAYLOAD_LIMIT = 65536;

public class NexusSignin : Object {
    private MainLoop loop = new MainLoop ();
    private Gtk.Window window;
    private WebKit.WebView view;
    private WebKit.UserContentManager content = new WebKit.UserContentManager ();
    private DataInputStream input;
    private int64 leg = 0;
    // New for every leg: a page from the one before, or a frame inside the page, has neither
    private string? handler = null;
    private string? token = null;
    private int status = 0;

    private static bool trusted (string? uri) {
        if (uri == null)
            return false;
#if TEST_ORIGIN
        var test = Environment.get_variable ("NEXUS_SIGNIN_TEST_ORIGIN");
        if (test != null && uri.has_prefix (test + "/"))
            return true;
#endif
        try {
            var parsed = Uri.parse (uri, UriFlags.NONE);
            return parsed.get_scheme () == "https" && parsed.get_userinfo () == null
                && (parsed.get_port () == -1 || parsed.get_port () == 443) && parsed.get_host () in HOSTS;
        } catch (Error e) {
            return false;
        }
    }

    private static string origin_of (string uri) {
        try {
            var parsed = Uri.parse (uri, UriFlags.NONE);
            var port = parsed.get_port ();
            var standard = parsed.get_scheme () == "https" ? 443 : 80;
            return "%s://%s%s".printf (parsed.get_scheme (), parsed.get_host (),
                                       port == -1 || port == standard ? "" : ":%d".printf (port));
        } catch (Error e) {
            return "";
        }
    }

    private static string random_name () {
        var bytes = new uint8[24];
        try {
            size_t read;
            File.new_for_path ("/dev/urandom").read ().read_all (bytes, out read);
        } catch (Error e) {
            error ("No random bytes: %s", e.message);
        }
        var name = new StringBuilder ("nexus");
        foreach (var byte in bytes)
            name.append_printf ("%02x", byte);
        return name.str;
    }

    private void build () {
        view = (WebKit.WebView) Object.new (typeof (WebKit.WebView),
                                            "network-session", new WebKit.NetworkSession.ephemeral (),
                                            "user-content-manager", content);
        var settings = view.get_settings ();
        settings.user_agent = USER_AGENT;
        settings.enable_developer_extras = false;
        settings.javascript_can_open_windows_automatically = false;

        view.decide_policy.connect ((decision, type) => {
            if (type == WebKit.PolicyDecisionType.NAVIGATION_ACTION) {
                var uri = ((WebKit.NavigationPolicyDecision) decision).navigation_action.get_request ().uri;
                // Frames included: nothing but Microsoft's sign-in hosts is ever shown
                if (uri.has_prefix ("about:") || trusted (uri))
                    return false;
            } else if (type == WebKit.PolicyDecisionType.RESPONSE
                       && ((WebKit.ResponsePolicyDecision) decision).is_mime_type_supported ()) {
                return false;
            }
            decision.ignore ();
            return true;
        });
        view.create.connect (() => null);
        view.permission_request.connect ((request) => {
            request.deny ();
            return true;
        });
        view.context_menu.connect (() => true);
        view.network_session.download_started.connect ((download) => download.cancel ());
        view.web_process_terminated.connect (() => finish (1));

        window = new Gtk.Window () {
            title = "Sign in to Microsoft",
            default_width = 520,
            default_height = 700,
            child = view
        };
        window.close_request.connect (() => {
            finish (0);
            return false;
        });
    }

    private void forget () {
        content.remove_all_scripts ();
        if (handler != null)
            content.unregister_script_message_handler (handler, null);
        handler = null;
        token = null;
    }

    private void received (JSC.Value value) {
        if (handler == null || !value.is_string ())
            return;
        var parser = new Json.Parser ();
        try {
            parser.load_from_data (value.to_string ());
        } catch (Error e) {
            return;
        }
        var root = parser.get_root ();
        if (root == null || root.get_node_type () != Json.NodeType.OBJECT)
            return;
        var message = root.get_object ();
        var origin = message.get_string_member_with_default ("origin", "");
        var payload = message.get_string_member_with_default ("payload", "");
        if (message.get_string_member_with_default ("token", "") != token || payload.length > PAYLOAD_LIMIT)
            return;
        // Still the page on screen, and one that may speak
        if (!trusted (view.uri) || origin_of (view.uri) != origin)
            return;

        var builder = new Json.Builder ();
        builder.begin_object ();
        builder.set_member_name ("type").add_string_value ("message");
        builder.set_member_name ("leg").add_int_value (leg);
        builder.set_member_name ("origin").add_string_value (origin);
        builder.set_member_name ("payload").add_string_value (payload);
        builder.end_object ();
        var generator = new Json.Generator () { root = builder.get_root () };
        stdout.printf ("%s\n", generator.to_data (null));
        stdout.flush ();
    }

    private bool open (Json.Object command) {
        var url = command.get_string_member_with_default ("url", "");
        var script = command.get_string_member_with_default ("script", "");
        var next = command.get_int_member_with_default ("leg", 0);
        if (!trusted (url) || script == "" || next <= leg)
            return false;

        forget ();
        leg = next;
        handler = random_name ();
        token = random_name ();
        content.register_script_message_handler (handler, null);
        content.script_message_received[handler].connect (received);
        // Kept from before the page's own scripts run, and only in the top frame
        content.add_script (new WebKit.UserScript (
            """(() => { const post = window.webkit.messageHandlers["%s"], text = JSON.stringify;
const CHANNEL = payload => post.postMessage(text({token: "%s", origin: location.origin, payload}));
%s
})();""".printf (handler, token, script),
            WebKit.UserContentInjectedFrames.TOP_FRAME, WebKit.UserScriptInjectionTime.START, null, null));

        var request = new WebKit.URIRequest (url);
        if (command.has_member ("headers")) {
            var headers = command.get_object_member ("headers");
            foreach (var name in headers.get_members ())
                request.get_http_headers ().replace (name, headers.get_string_member (name));
        }
        view.load_request (request);
        window.present ();
        return true;
    }

    private bool run_command (string line) {
        var parser = new Json.Parser ();
        try {
            parser.load_from_data (line);
        } catch (Error e) {
            return false;
        }
        var root = parser.get_root ();
        if (root == null || root.get_node_type () != Json.NodeType.OBJECT)
            return false;
        var command = root.get_object ();
        var current = command.get_int_member_with_default ("leg", 0);

        switch (command.get_string_member_with_default ("type", "")) {
            case "open":
                return open (command);
            case "eval":
                var origin = command.get_string_member_with_default ("origin", "");
                if (current != leg || handler == null || view.uri == null || origin_of (view.uri) != origin)
                    return true; // the page has moved on
                view.evaluate_javascript.begin (command.get_string_member_with_default ("script", ""), -1, null, null, null);
                return true;
            case "close":
                if (current == leg)
                    forget ();
                return true;
            default:
                return false;
        }
    }

    private async void listen () {
        try {
            while (true) {
                var line = yield input.read_line_utf8_async ();
                if (line == null) {
                    finish (0);
                    return;
                }
                if (!run_command (line)) {
                    finish (1);
                    return;
                }
            }
        } catch (Error e) {
            finish (1);
        }
    }

    private void finish (int code) {
        status = code;
        loop.quit ();
    }

    public int run () {
        input = new DataInputStream (new UnixInputStream (0, false));
        build ();
        listen.begin ();
        loop.run ();
        window.destroy ();
        return status;
    }

    public static int main (string[] args) {
        // The window belongs to the launcher as far as the desktop is concerned
        Environment.set_prgname ("org.xodusgaming.nexus");
        Gtk.init ();
        return new NexusSignin ().run ();
    }
}
