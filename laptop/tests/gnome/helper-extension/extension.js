// Test-only helper for integration tests in a throwaway headless GNOME Shell.
// It is only ever loaded in that isolated session, never installed for real use.

import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Shell from 'gi://Shell';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const XML = `
<node>
  <interface name="test.OtpBridge.Helper">
    <method name="Screenshot">
      <arg type="s" direction="in" name="path"/>
      <arg type="b" direction="out" name="ok"/>
    </method>
    <method name="GetClipboard">
      <arg type="s" direction="out" name="text"/>
    </method>
    <method name="Lock"/>
    <method name="Unlock"/>
    <method name="IsLocked">
      <arg type="b" direction="out" name="locked"/>
    </method>
    <method name="DescribePopup">
      <arg type="s" direction="out" name="tree"/>
    </method>
  </interface>
</node>`;

class Helper {
    ScreenshotAsync([path], invocation) {
        const stream = Gio.File.new_for_path(path).replace(null, false, Gio.FileCreateFlags.NONE, null);
        const shooter = new Shell.Screenshot();
        shooter.screenshot(false, stream, (obj, res) => {
            try {
                obj.screenshot_finish(res);
                stream.close(null);
                invocation.return_value(new GLib.Variant('(b)', [true]));
            } catch (e) {
                invocation.return_value(new GLib.Variant('(b)', [false]));
            }
        });
    }

    GetClipboardAsync(_params, invocation) {
        St.Clipboard.get_default().get_text(St.ClipboardType.CLIPBOARD, (_c, text) => {
            invocation.return_value(new GLib.Variant('(s)', [text ?? '']));
        });
    }

    Lock() {
        Main.screenShield.lock(false);
    }

    Unlock() {
        Main.screenShield.deactivate(false);
    }

    IsLocked() {
        return Main.sessionMode.isLocked;
    }

    // Layout of the visible OTP Bridge popup, for debugging tests.
    DescribePopup() {
        const popup = Main.layoutManager.uiGroup.get_children()
            .find(a => a.style_class?.includes('otpb-popup'));
        if (!popup)
            return 'no popup';
        const lines = [];
        const walk = (actor, depth) => {
            const box = actor.get_allocation_box();
            const [, natW] = actor.get_preferred_width(-1);
            const [, natH] = actor.get_preferred_height(-1);
            lines.push(`${'  '.repeat(depth)}${actor.constructor.name} .${actor.style_class ?? ''} ` +
                `text=${JSON.stringify(actor.text ?? '')} alloc=${Math.round(box.x1)},${Math.round(box.y1)} ` +
                `${Math.round(box.get_width())}x${Math.round(box.get_height())} nat=${Math.round(natW)}x${Math.round(natH)} ` +
                `visible=${actor.visible} opacity=${actor.opacity}`);
            actor.get_children().forEach(c => walk(c, depth + 1));
        };
        walk(popup, 0);
        return lines.join('\n');
    }
}

export default class TestHelper extends Extension {
    enable() {
        this._impl = Gio.DBusExportedObject.wrapJSObject(XML, new Helper());
        this._impl.export(Gio.DBus.session, '/test/Helper');
        this._id = Gio.bus_own_name_on_connection(Gio.DBus.session, 'test.OtpBridge.Helper',
            Gio.BusNameOwnerFlags.NONE, null, null);
    }

    disable() {
        Gio.bus_unown_name(this._id);
        this._impl.unexport();
    }
}
