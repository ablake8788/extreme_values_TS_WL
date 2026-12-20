// Titanium Analytics — one file that carries the branded demo page (index.html).
// © 2026 Titanium Analytics. Copyright protected. All rights reserved.
// Double-click: the page opens in its own window (Microsoft Edge app mode, no address bar),
// or in the default browser when Edge is not there. Nothing is installed; no internet needed.
package main

import (
	"bytes"
	_ "embed"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
)

//go:embed index.html
var page []byte

func main() {
	dir := filepath.Join(os.TempDir(), "Titanium Analytics Demo")
	if base, err := os.UserCacheDir(); err == nil { // %LOCALAPPDATA%
		dir = filepath.Join(base, "Titanium Analytics Demo")
	}
	if err := os.MkdirAll(dir, 0o755); err != nil {
		fail("Could not create the demo folder:\n" + dir + "\n" + err.Error())
		return
	}
	file := filepath.Join(dir, "index.html")
	if old, err := os.ReadFile(file); err != nil || !bytes.Equal(old, page) {
		if err := os.WriteFile(file, page, 0o644); err != nil {
			fail("Could not write the demo page to " + file + ":\n" + err.Error())
			return
		}
	}
	link := (&url.URL{Scheme: "file", Path: "/" + filepath.ToSlash(file)}).String()

	// 1. its own window: Edge (or Chrome) in app mode with a separate small profile
	for _, b := range browsers() {
		if _, err := os.Stat(b); err == nil {
			cmd := exec.Command(b, "--app="+link, "--window-size=1440,900", "--no-first-run",
				"--no-default-browser-check", "--user-data-dir="+filepath.Join(dir, "window"))
			if cmd.Start() == nil {
				return
			}
		}
	}
	// 2. the default browser
	if exec.Command("rundll32", "url.dll,FileProtocolHandler", link).Start() == nil {
		return
	}
	fail("Could not open a browser. Open this file yourself:\n" + file)
}

func browsers() []string {
	var out []string
	for _, env := range []string{"ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"} {
		if root := os.Getenv(env); root != "" {
			out = append(out, filepath.Join(root, "Microsoft", "Edge", "Application", "msedge.exe"))
		}
	}
	for _, env := range []string{"ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"} {
		if root := os.Getenv(env); root != "" {
			out = append(out, filepath.Join(root, "Google", "Chrome", "Application", "chrome.exe"))
		}
	}
	return out
}

// fail shows a Windows message box (the program has no console window).
func fail(msg string) {
	user32 := syscall.NewLazyDLL("user32.dll")
	box := user32.NewProc("MessageBoxW")
	t, _ := syscall.UTF16PtrFromString("Titanium Analytics")
	m, _ := syscall.UTF16PtrFromString(msg)
	box.Call(0, uintptr(unsafePointer(m)), uintptr(unsafePointer(t)), 0x10)
}
