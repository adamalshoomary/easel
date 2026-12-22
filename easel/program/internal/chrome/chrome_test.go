package chrome

import (
	"os/user"
	"testing"
)

func TestChromeGetsTheRealHomeFolder(t *testing.T) {
	if system != "darwin" {
		t.Skip("only a Mac keeps the keychain in the home folder")
	}
	t.Setenv("HOME", t.TempDir())
	env := environment()
	u, err := user.Current()
	if err != nil || env[len(env)-1] != "HOME="+u.HomeDir || u.HomeDir == "" {
		t.Fatalf("Chrome would get %q", env[len(env)-1])
	}
}

func TestUserAgentNamesAVisibleChrome(t *testing.T) {
	for system, want := range map[string]string{
		"darwin":  "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36",
		"windows": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36",
		"linux":   "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36",
	} {
		if got := UserAgent("155.0.8059.84", system); got != want {
			t.Errorf("%s: %s", system, got)
		}
	}
	if UserAgent("", "darwin") != "" || UserAgent("unknown", "darwin") != "" {
		t.Error("a user agent with no version")
	}
}

func TestKeyring(t *testing.T) {
	for names, want := range map[string]string{
		"   array [\n      string \"org.freedesktop.DBus\"\n      string \"org.freedesktop.secrets\"\n   ]\n": "gnome-libsecret",
		"(['org.freedesktop.DBus', 'org.kde.kwalletd6'],)\n":                                                  "kwallet6",
		"   array [\n      string \"org.freedesktop.DBus\"\n   ]\n":                                           "",
		"": "",
	} {
		if got := keyringIn(names); got != want {
			t.Errorf("%q gives %q", names, got)
		}
	}
}

func TestNewestChromeFolder(t *testing.T) {
	if !newer("158.0.10000.2", "158.0.9999.10") || newer("99.0.0.1", "100.0.0.0") || !newer("1.2.3.4", "") {
		t.Error("the versions compare wrongly")
	}
}
