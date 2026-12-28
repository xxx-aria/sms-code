// OTP Bridge — GNOME Shell helper.
//
// Shows code popups and manages the clipboard on behalf of the otp-bridge
// service, which calls it over D-Bus. Running inside the shell is what makes
// free positioning and focus-free clipboard access possible on Wayland.
//
// Privacy: a code is kept in memory only while its popup is visible (or, if
// the screen is locked, until unlock but at most two minutes). Nothing is
// logged or written anywhere. Popups are never drawn on the lock screen.

import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Pango from 'gi://Pango';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const BUS_NAME = 'io.github.xxx_aria.OtpBridge';
const OBJECT_PATH = '/io/github/xxx_aria/OtpBridge';
const VERSION = '0.2.1';

const IFACE_XML = `
<node>
  <interface name="io.github.xxx_aria.OtpBridge.Shell">
    <method name="Ping">
      <arg type="s" direction="out" name="version"/>
    </method>
    <method name="ShowCode">
      <arg type="s" direction="in" name="id"/>
      <arg type="s" direction="in" name="code"/>
      <arg type="s" direction="in" name="source"/>
      <arg type="b" direction="in" name="copied"/>
      <arg type="a{sv}" direction="in" name="options"/>
    </method>
    <method name="SetClipboard">
      <arg type="s" direction="in" name="text"/>
    </method>
    <method name="ClearClipboardIf">
      <arg type="s" direction="in" name="text"/>
      <arg type="b" direction="out" name="cleared"/>
    </method>
    <signal name="Copied"><arg type="s" name="id"/></signal>
    <signal name="Closed"><arg type="s" name="id"/></signal>
  </interface>
</node>`;

// A light sanity check only: the service validates codes strictly. Kept loose on purpose,
// so a change of the code format never needs a new extension (= log out and in).
const CODE_RE = /^(?=[A-Za-z0-9-]*[0-9])[A-Za-z0-9-]{4,16}$/;
const LOCKED_MAX_AGE_US = 120 * GLib.USEC_PER_SEC;
const MARGIN = 16;
const TICK_MS = 50;
const AFTER_COPY_MS = 1500;

const STYLES = ['card', 'pill', 'bold', 'minimal'];
const POSITIONS = ['top-left', 'top', 'top-right', 'center', 'bottom-left', 'bottom', 'bottom-right'];
const SIZE_FACTOR = {small: 0.85, normal: 1, large: 1.25};
// Per style: digit size (pt) and popup width (px, 0 = fit content).
const METRICS = {
    card: {codePt: 30, width: 340},
    pill: {codePt: 18, width: 0},
    bold: {codePt: 44, width: 360},
    minimal: {codePt: 22, width: 0},
};

function option(options, key, fallback) {
    const value = options?.[key];
    if (value === undefined || value === null)
        return fallback;
    return value instanceof GLib.Variant ? value.recursiveUnpack() : value;
}

function oneOf(value, allowed, fallback) {
    return allowed.includes(value) ? value : fallback;
}

function formatCode(code) {
    if (!/^\d+$/.test(code))
        return code;
    if (code.length === 6)
        return `${code.slice(0, 3)} ${code.slice(3)}`;
    if (code.length === 8)
        return `${code.slice(0, 4)} ${code.slice(4)}`;
    return code;
}

function sourceIcon(source) {
    const s = source.toLowerCase();
    if (s === 'sms' || s === 'messages')
        return 'mail-unread-symbolic';
    if (s === 'preview' || s === 'test')
        return 'dialog-password-symbolic';
    return 'chat-message-new-symbolic';
}

class CodePopup {
    constructor(request, {interfaceSettings, onCopy, onClosed}) {
        this.request = request;
        this.id = request.id;
        this._code = request.code;
        this._onCopy = onCopy;
        this._onClosed = onClosed;

        const o = request.options;
        this._style = oneOf(option(o, 'style', 'card'), STYLES, 'card');
        this._position = oneOf(option(o, 'position', 'top-right'), POSITIONS, 'top-right');
        this._factor = SIZE_FACTOR[option(o, 'size', 'normal')] ?? 1;
        this._monitorMode = option(o, 'monitor', 'active');
        this._durationMs = Math.max(3, option(o, 'duration', 15)) * 1000;
        this._clearAfter = option(o, 'clear_after', 45);
        this._preview = option(o, 'preview', false);

        let theme = option(o, 'theme', 'auto');
        if (theme !== 'light' && theme !== 'dark')
            theme = interfaceSettings.get_string('color-scheme') === 'prefer-dark' ? 'dark' : 'light';
        this._theme = theme;

        // Counted from arrival, so it stays right when shown late (after unlocking).
        this._clearDeadline = request.copied
            ? request.receivedAt + this._clearAfter * GLib.USEC_PER_SEC
            : 0;
        this._elapsed = 0;
        this._closed = false;
        this._destroyed = false;
        this._tickId = 0;
        this._feedbackId = 0;

        this._build();
    }

    // ── Construction ────────────────────────────────────────────────

    _build() {
        const horizontal = this._style === 'pill';
        this.actor = new St.BoxLayout({
            style_class: `otpb-popup otpb-${this._style} otpb-${this._theme}`,
            orientation: horizontal ? Clutter.Orientation.HORIZONTAL : Clutter.Orientation.VERTICAL,
            reactive: true,
            track_hover: true,
            opacity: 0,
        });
        const m = METRICS[this._style];
        const rootStyle = [`font-size: ${(11 * this._factor).toFixed(1)}pt;`];
        if (m.width)
            rootStyle.push(`width: ${Math.round(m.width * this._factor)}px;`);
        this.actor.set_style(rootStyle.join(' '));
        this.actor.connect('destroy', () => this._onDestroy());

        this._icon = new St.Icon({
            icon_name: sourceIcon(this.request.source),
            style_class: 'otpb-icon',
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._source = new St.Label({
            text: this.request.source,
            style_class: 'otpb-source',
            y_align: Clutter.ActorAlign.CENTER,
        });

        this._codeLabel = new St.Label({text: formatCode(this._code), style_class: 'otpb-code'});
        // Codes with letters in a monospace font, so 0/O and 1/l/I are easy to tell apart.
        if (!/^\d+$/.test(this._code))
            this._codeLabel.add_style_class_name('otpb-alnum');
        this._codeLabel.set_style(`font-size: ${(m.codePt * this._factor).toFixed(1)}pt;`);
        // A code must never be shown cut off with "…".
        this._codeLabel.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
        this._codeButton = new St.Button({
            style_class: 'otpb-code-button',
            child: this._codeLabel,
            can_focus: false,
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._codeButton.connect('clicked', () => this._copy());

        this._status = new St.Label({
            style_class: 'otpb-status',
            y_align: Clutter.ActorAlign.CENTER,
            x_expand: true,
        });

        this._copyIcon = new St.Icon({icon_name: 'edit-copy-symbolic', style_class: 'otpb-copy-icon'});
        this._copyLabel = new St.Label({text: 'Copy', y_align: Clutter.ActorAlign.CENTER});
        const copyBox = new St.BoxLayout({style_class: 'otpb-copy-box', x_align: Clutter.ActorAlign.CENTER});
        copyBox.add_child(this._copyIcon);
        if (this._style !== 'pill')
            copyBox.add_child(this._copyLabel);
        this._copyButton = new St.Button({
            style_class: 'otpb-copy',
            child: copyBox,
            can_focus: false,
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._copyButton.connect('clicked', () => this._copy());

        this._closeButton = new St.Button({
            style_class: 'otpb-close',
            child: new St.Icon({icon_name: 'window-close-symbolic', style_class: 'otpb-close-icon'}),
            can_focus: false,
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._closeButton.connect('clicked', () => this.close());

        this._bar = new St.Widget({style_class: 'otpb-bar', x_expand: true, y_expand: true});
        this._bar.set_pivot_point(0, 0.5);
        this._track = new St.Widget({
            style_class: 'otpb-track',
            layout_manager: new Clutter.BinLayout(),
            x_expand: true,
        });
        this._track.add_child(this._bar);

        const row = (styleClass, children) => {
            const box = new St.BoxLayout({style_class: styleClass, x_expand: true});
            children.forEach(c => box.add_child(c));
            return box;
        };

        switch (this._style) {
        case 'pill':
            this._source.x_expand = false;
            [this._icon, this._source, this._codeButton, this._copyButton, this._closeButton]
                .forEach(c => this.actor.add_child(c));
            break;
        case 'bold':
            this._source.x_expand = true;
            this._codeButton.x_align = Clutter.ActorAlign.CENTER;
            this._status.x_align = Clutter.ActorAlign.CENTER;
            this._status.add_style_class_name('otpb-center');
            this._copyButton.x_expand = true;
            this.actor.add_child(row('otpb-header', [this._icon, this._source, this._closeButton]));
            this.actor.add_child(this._codeButton);
            this.actor.add_child(this._status);
            this.actor.add_child(this._copyButton);
            this.actor.add_child(this._track);
            break;
        case 'minimal':
            this._codeButton.x_align = Clutter.ActorAlign.START;
            this.actor.add_child(this._codeButton);
            this.actor.add_child(row('otpb-meta', [this._source, this._status]));
            break;
        default: // card
            this._source.x_expand = true;
            this._codeButton.x_align = Clutter.ActorAlign.START;
            this.actor.add_child(row('otpb-header', [this._icon, this._source, this._closeButton]));
            this.actor.add_child(this._codeButton);
            this.actor.add_child(row('otpb-footer', [this._status, this._copyButton]));
            this.actor.add_child(this._track);
        }

        this._updateStatus();
    }

    // ── Lifecycle ───────────────────────────────────────────────────

    show() {
        Main.layoutManager.addTopChrome(this.actor);
        this._place();

        const vertical = this._position.split('-')[0];
        this._enterOffset = vertical === 'top' ? -14 : vertical === 'bottom' ? 14 : 0;
        this.actor.translation_y = this._enterOffset;
        this.actor.set_pivot_point(0.5, 0.5);
        if (this._position === 'center')
            this.actor.set_scale(0.94, 0.94);
        this.actor.ease({
            opacity: 255,
            translation_y: 0,
            scale_x: 1,
            scale_y: 1,
            duration: 220,
            mode: Clutter.AnimationMode.EASE_OUT_CUBIC,
        });

        this._tickId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, TICK_MS, () => this._tick());
    }

    close() {
        if (this._closed)
            return;
        this._closed = true;
        this._stopTimers();
        this._onClosed(this.id);
        this.actor.ease({
            opacity: 0,
            translation_y: this._enterOffset / 2,
            duration: 160,
            mode: Clutter.AnimationMode.EASE_IN_QUAD,
            onStopped: () => this.actor.destroy(),
        });
    }

    // Immediate removal, e.g. when replaced, on lock or when the extension stops.
    destroy({silent = false} = {}) {
        this._stopTimers();
        if (!this._closed) {
            this._closed = true;
            if (!silent)
                this._onClosed(this.id);
        }
        if (!this._destroyed)
            this.actor.destroy();
    }

    _onDestroy() {
        this._destroyed = true;
        this._stopTimers();
        this._code = null;
    }

    _stopTimers() {
        if (this._tickId) {
            GLib.source_remove(this._tickId);
            this._tickId = 0;
        }
        if (this._feedbackId) {
            GLib.source_remove(this._feedbackId);
            this._feedbackId = 0;
        }
    }

    // ── Behaviour ───────────────────────────────────────────────────

    _place() {
        const lm = Main.layoutManager;
        let index = lm.primaryIndex;
        if (this._monitorMode !== 'primary' && lm.focusIndex >= 0)
            index = lm.focusIndex;
        const area = lm.getWorkAreaForMonitor(index);

        const [, natWidth] = this.actor.get_preferred_width(-1);
        const [, natHeight] = this.actor.get_preferred_height(natWidth);

        const [vertical, horizontal = 'center'] =
            this._position === 'center' ? ['center', 'center']
                : this._position.includes('-') ? this._position.split('-')
                    : [this._position, 'center'];

        let x = area.x + Math.round((area.width - natWidth) / 2);
        if (horizontal === 'left')
            x = area.x + MARGIN;
        else if (horizontal === 'right')
            x = area.x + area.width - natWidth - MARGIN;

        let y = area.y + Math.round((area.height - natHeight) / 2);
        if (vertical === 'top')
            y = area.y + MARGIN;
        else if (vertical === 'bottom')
            y = area.y + area.height - natHeight - MARGIN;

        this.actor.set_position(x, y);
    }

    _tick() {
        if (!this.actor.hover)
            this._elapsed += TICK_MS;
        const left = Math.max(0, 1 - this._elapsed / this._durationMs);
        this._bar.scale_x = left;
        this._updateStatus();
        if (this._elapsed >= this._durationMs) {
            this._tickId = 0;
            this.close();
            return GLib.SOURCE_REMOVE;
        }
        return GLib.SOURCE_CONTINUE;
    }

    _updateStatus() {
        let text;
        if (this._preview) {
            text = 'Preview';
        } else if (this._clearDeadline) {
            const left = Math.ceil((this._clearDeadline - GLib.get_monotonic_time()) / GLib.USEC_PER_SEC);
            text = left > 0 ? `Copied · clears in ${left} s` : 'Cleared from clipboard';
        } else {
            text = this._style === 'minimal' ? 'Click to copy' : 'Not copied yet';
        }
        if (this._style === 'minimal')
            text = `· ${text}`;
        if (this._status.text !== text)
            this._status.text = text;
    }

    _copy() {
        if (this._closed || this._code === null)
            return;
        if (!this._preview) {
            St.Clipboard.get_default().set_text(St.ClipboardType.CLIPBOARD, this._code);
            this._clearDeadline = GLib.get_monotonic_time() + this._clearAfter * GLib.USEC_PER_SEC;
            this._onCopy(this.id);
        }
        this._showCopiedFeedback();
        // Fade out shortly after; hovering still keeps the popup open.
        this._durationMs = Math.min(this._durationMs, this._elapsed + AFTER_COPY_MS);
    }

    _showCopiedFeedback() {
        this._copyIcon.icon_name = 'object-select-symbolic';
        this._copyLabel.text = 'Copied';
        this.actor.add_style_class_name('otpb-just-copied');
        if (this._feedbackId)
            GLib.source_remove(this._feedbackId);
        this._feedbackId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 1400, () => {
            this._feedbackId = 0;
            this._copyIcon.icon_name = 'edit-copy-symbolic';
            this._copyLabel.text = 'Copy';
            this.actor.remove_style_class_name('otpb-just-copied');
            return GLib.SOURCE_REMOVE;
        });
    }
}

class ShellService {
    constructor(extension) {
        this._ext = extension;
    }

    Ping() {
        return VERSION;
    }

    ShowCode(id, code, source, copied, options) {
        if (!CODE_RE.test(code))
            throw new Error('Invalid code');
        this._ext.showCode({
            id,
            code,
            source: String(source).slice(0, 40),
            copied,
            options,
            receivedAt: GLib.get_monotonic_time(),
        });
    }

    SetClipboard(text) {
        if (text.length > 64)
            throw new Error('Text too long');
        St.Clipboard.get_default().set_text(St.ClipboardType.CLIPBOARD, text);
    }

    ClearClipboardIfAsync([text], invocation) {
        const clipboard = St.Clipboard.get_default();
        clipboard.get_text(St.ClipboardType.CLIPBOARD, (_clipboard, current) => {
            const same = current === text;
            if (same)
                clipboard.set_text(St.ClipboardType.CLIPBOARD, '');
            invocation.return_value(new GLib.Variant('(b)', [same]));
        });
    }
}

export default class OtpBridgeExtension extends Extension {
    enable() {
        this._interfaceSettings = new Gio.Settings({schema_id: 'org.gnome.desktop.interface'});
        this._popup = null;
        this._pending = null;

        this._dbus = Gio.DBusExportedObject.wrapJSObject(IFACE_XML, new ShellService(this));
        this._dbus.export(Gio.DBus.session, OBJECT_PATH);
        this._nameId = Gio.bus_own_name_on_connection(
            Gio.DBus.session, BUS_NAME, Gio.BusNameOwnerFlags.NONE, null, null);

        this._sessionId = Main.sessionMode.connect('updated', () => this._onSessionModeChanged());
    }

    disable() {
        Main.sessionMode.disconnect(this._sessionId);
        Gio.bus_unown_name(this._nameId);
        this._dbus.unexport();
        this._dbus = null;
        this._popup?.destroy({silent: true});
        this._popup = null;
        this._pending = null;
        this._interfaceSettings = null;
    }

    get _locked() {
        return Main.sessionMode.isLocked || Main.sessionMode.isGreeter;
    }

    showCode(request) {
        if (this._locked) {
            if (this._pending)
                this._emit('Closed', this._pending.id);
            this._pending = request;
            return;
        }
        this._show(request);
    }

    _show(request) {
        this._popup?.destroy();
        const popup = new CodePopup(request, {
            interfaceSettings: this._interfaceSettings,
            onCopy: id => this._emit('Copied', id),
            onClosed: id => {
                this._emit('Closed', id);
                if (this._popup === popup)
                    this._popup = null;
            },
        });
        this._popup = popup;
        popup.show();
    }

    _onSessionModeChanged() {
        if (this._locked) {
            // Never show codes on the lock screen; bring the popup back after unlock.
            if (this._popup) {
                this._pending = this._popup.request;
                this._popup.destroy({silent: true});
                this._popup = null;
            }
            return;
        }
        const pending = this._pending;
        this._pending = null;
        if (!pending)
            return;
        if (GLib.get_monotonic_time() - pending.receivedAt < LOCKED_MAX_AGE_US)
            this._show(pending);
        else
            this._emit('Closed', pending.id);
    }

    _emit(signal, id) {
        this._dbus?.emit_signal(signal, new GLib.Variant('(s)', [id]));
    }
}
