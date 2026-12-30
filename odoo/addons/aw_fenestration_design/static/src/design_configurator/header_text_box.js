import { Component, useEffect, useRef } from "@odoo/owl";

/**
 * A text or number box for the configurator's header (Design Ref, Location)
 * and the Pricing tab's manual rate.
 *
 * UNCONTROLLED on purpose, like SizeBox: the input binds no value. OWL writes
 * a bound value back whenever the component renders, and the first keystroke
 * after a save flips the dirty flag, which renders: the stored value was put
 * back over what was being typed, so the first backspace (or the first
 * letter) was lost. Here the value is written into the element only when it
 * is not being edited (on mount, or when the stored value changes while the
 * box is not focused); typing never writes it, so one backspace removes one
 * character and the caret stays where it is.
 *
 * The value is committed on blur or Enter, once, and only when it differs
 * from what was stored. Escape puts the stored value back.
 */
export class HeaderTextBox extends Component {
    static template = "aw_fenestration_design.HeaderTextBox";
    static props = {
        value: { type: String, optional: true },
        type: { type: String, optional: true },
        step: { type: String, optional: true },
        min: { type: String, optional: true },
        placeholder: { type: String, optional: true },
        class: { type: String, optional: true },
        field: { type: String, optional: true },
        onInput: { type: Function, optional: true },
        onCommit: Function,
    };

    setup() {
        this.input = useRef("input");
        // What the box last held as a settled value (stored or committed).
        this.settled = null;
        useEffect(
            (value) => {
                const el = this.input.el;
                this.settled = value;
                // Never over text being typed: only a box that is not focused.
                if (el && !this.isFocused(el) && el.value !== value) {
                    el.value = value;
                }
            },
            () => [this.props.value || ""]
        );
    }

    isFocused(el) {
        return typeof document !== "undefined" && document.activeElement === el;
    }

    onInput() {
        this.props.onInput?.();
    }

    commit() {
        const el = this.input.el;
        if (!el) {
            return;
        }
        const text = el.value;
        if (text === this.settled) {
            return;
        }
        this.settled = text;
        this.props.onCommit(text);
    }

    onKeydown(ev) {
        if (ev.key === "Enter") {
            this.commit();
        } else if (ev.key === "Escape") {
            const el = this.input.el;
            if (el) {
                el.value = this.props.value || "";
                this.settled = el.value;
            }
        }
    }
}
