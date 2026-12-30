# -*- coding: utf-8 -*-
import logging

from odoo import _, api, fields, models
from markupsafe import Markup
from odoo.exceptions import UserError
from odoo.tools.misc import formatLang

from .natural import natural_key

_logger = logging.getLogger(__name__)


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    # aw.design.sale_order_id is a stored related on sale_order_line_id.order_id,
    # so it's a real column and can carry this One2many.
    aw_design_ids = fields.One2many(
        'aw.design', 'sale_order_id', string='Fenestration Designs')
    # The same windows in Design Ref order (W1, W2, W10; D8 before W1) for the
    # Fenestration tab. Not stored: aw.design._order stays 'id', which a dozen
    # callers rely on, and a natural order cannot be a SQL order anyway.
    aw_design_sorted_ids = fields.One2many(
        'aw.design', 'sale_order_id', string='Windows',
        compute='_compute_aw_design_sorted_ids')

    @api.depends('aw_design_ids.name')
    def _compute_aw_design_sorted_ids(self):
        for order in self:
            order.aw_design_sorted_ids = order.aw_design_ids.sorted(
                key=lambda d: natural_key(d.name, d.id))

    def _aw_sort_lines_by_ref(self):
        """Rewrite the line `sequence` so the lines read in Design Ref order:
        letters, then the number as a number (D8 before W1, W2 before W10);
        a section or note line stays under the line above it (one before the first
        window stays at the top); plain lines with no window go last. Draft and sent
        quotations only: a confirmed order's sequence is never touched. Only
        a line whose sequence changes is written."""
        for order in self:
            if order.state not in ('draft', 'sent'):
                continue
            current = order.order_line.sorted(lambda l: (l.sequence, l.id))
            # A window's line carries the section and note lines directly under
            # it; a heading before the first line stays at the top.
            head, groups = [], []
            for line in current:
                if line.display_type:
                    (groups[-1]['lines'] if groups else head).append(line)
                    continue
                design = line.aw_design_ids[:1]
                key = (natural_key(design.name, design.id)
                       if design and design.name else None)
                groups.append({'key': key, 'lines': [line]})
            with_ref = sorted((g for g in groups if g['key'] is not None),
                              key=lambda g: g['key'])
            plain = [g for g in groups if g['key'] is None]
            wanted = list(head)
            for group in with_ref + plain:
                wanted.extend(group['lines'])
            for index, line in enumerate(wanted, start=1):
                if line.sequence != index * 10:
                    line.sequence = index * 10

    def action_sort_by_ref(self):
        self._aw_sort_lines_by_ref()
        return True

    # The quote's drawing check: windows whose picture the quotation will leave
    # out. Not stored (no column); only read on a quotation still being made.
    aw_drawing_issue_count = fields.Integer(
        compute='_compute_aw_drawing_issues')
    aw_drawing_issue_html = fields.Html(
        compute='_compute_aw_drawing_issues', sanitize=False)

    DRAWING_LIST_MAX = 30

    @api.depends('aw_design_ids.elevation_is_current',
                 'aw_design_ids.elevation_svg', 'aw_design_ids.elevation_png',
                 'aw_design_ids.width_mm', 'aw_design_ids.height_mm', 'state')
    def _compute_aw_drawing_issues(self):
        for order in self:
            issues = []
            if order.state in ('draft', 'sent'):
                for design in order._aw_elevation_designs():
                    kind = design._elevation_state()
                    if kind == 'ok':
                        continue
                    where = ' (%s)' % design.location if design.location else ''
                    if kind == 'none':
                        why = _("no drawing yet, not opened in the configurator")
                    elif kind == 'stale':
                        why = _("drawing out of date")
                    else:
                        why = design._elevation_print_note()
                    issues.append((design.name or '', where, why))
            order.aw_drawing_issue_count = len(issues)
            if not issues:
                order.aw_drawing_issue_html = False
                continue
            shown = issues[:self.DRAWING_LIST_MAX]
            items = Markup('').join(
                Markup('<li>%s%s: %s</li>') % (name, where, why)
                for name, where, why in shown)
            more = (Markup('<li>%s</li>') % _("and %s more", len(issues) - len(shown))
                    if len(issues) > len(shown) else Markup(''))
            order.aw_drawing_issue_html = Markup(
                '<strong>%s</strong> %s<ul class="mb-0">%s%s</ul>') % (
                    _("%s window(s) have no current drawing.", len(issues)),
                    _("The quotation prints a grey note instead of their "
                      "picture, so it should not go out like this. Open each "
                      "in the configurator and save:"),
                    items, more)

    def _aw_site_address(self):
        """Where the window is going, on one line.

        The DELIVERY address, falling back to the customer's own: a
        fabricator's site is routinely not the billing address, and the
        shop floor needs the one the van goes to.

        Formatted by Odoo (`_display_address`) rather than assembled
        here, so a country's own address layout is respected, then
        flattened to one line because every consumer of this is a label
        or a QR payload. Blank lines are dropped -- a partner with no
        street would otherwise print ", , Lahore".
        """
        self.ensure_one()
        partner = self.partner_shipping_id or self.partner_id
        if not partner:
            return ''
        lines = partner._display_address(without_company=True).split('\n')
        return ', '.join(part.strip() for part in lines if part.strip())
    # One profile vendor per order: whose rates its windows are costed at.
    # Filled from the first window's series and changeable here; once set
    # it stays, whatever windows are added or removed afterwards.
    aw_profile_vendor_id = fields.Many2one(
        'res.partner', string='Profile vendor',
        compute='_compute_aw_profile_vendor', store=True, readonly=False,
        help="Whose rates the profiles on this quote are costed at.")
    aw_glass_vendor_id = fields.Many2one(
        'res.partner', string='Glass vendor',
        default=lambda self: self.env['aw.glass.type']
        ._default_glass_vendor().id or False,
        help="Whose glass rates the sheets on this quote are costed at.")
    aw_default_family_id = fields.Many2one(
        'aw.window.family', string='Default Family',
        ondelete='restrict',
        help="What every new window on this quote starts as. The "
             "profile system follows from the panels drawn.")
    # Phase 7e: one colour per quote, usually. Set it here and every
    # position added afterwards starts there; a design's own finish stays
    # freely editable, exactly like the family.
    aw_default_finish_id = fields.Many2one(
        'product.attribute.value', string='Default Finish',
        domain=lambda self: [(
            'attribute_id', '=',
            self.env.ref('aw_fenestration_core.aw_attribute_finish').id,
        )],
        help="The finish new windows on this quote start in. Each "
             "design's own finish can still be changed.")

    aw_default_series_id = fields.Many2one(
        'aw.window.series', string='Default Window Series',
        ondelete='restrict',
        help="Series every new window on this quote starts from. Leave "
             "blank to be asked each time. A window's own Series can "
             "always be changed afterwards on the design itself.")


    def write(self, vals):
        if 'aw_profile_vendor_id' not in vals:
            return super().write(vals)
        new_id = vals['aw_profile_vendor_id'] or False
        # Only a real change of an existing vendor: filling an empty one
        # is the compute's job, not a decision somebody made.
        changed = self.filtered(
            lambda o: o.aw_profile_vendor_id
            and o.aw_profile_vendor_id.id != new_id)
        if changed.filtered(lambda o: o.state not in ('draft', 'sent')):
            raise UserError(_(
                "Confirmed orders keep the rates of their date."))
        before = {o.id: sum(o.aw_design_ids.mapped('price_total'))
                  for o in changed}
        result = super().write(vals)
        for order in changed:
            order._recost_after_vendor_change(before[order.id])
        return result

    def _recost_after_vendor_change(self, total_before):
        """Cost every window again at the new vendor's rates, put the
        prices on the order lines, and say so in the chatter."""
        self.ensure_one()
        recosted, failed = 0, []
        for design in self.aw_design_ids:
            try:
                with self.env.cr.savepoint():
                    design._explode()
                recosted += 1
            except Exception:
                _logger.exception(
                    "aw_fenestration_design: re-costing %s failed",
                    design.display_name)
                failed.append(design.name or design.display_name)
        self.aw_design_ids._sync_sale_order_line()
        designs = self.aw_design_ids
        total_after = sum(designs.mapped('price_total'))
        manual = designs.filtered('manual_rate').mapped('name')
        body = _(
            "Profile vendor changed to %(vendor)s: %(count)s windows "
            "re-costed, total from %(before)s to %(after)s.",
            vendor=self.aw_profile_vendor_id.display_name or '',
            count=recosted,
            before=formatLang(self.env, total_before,
                              currency_obj=self.currency_id),
            after=formatLang(self.env, total_after,
                             currency_obj=self.currency_id))
        if manual:
            body += ' ' + _(
                "%(count)s window(s) have a manual rate, so their price "
                "is unchanged: %(refs)s.",
                count=len(manual), refs=', '.join(manual))
        if failed:
            body += ' ' + _(
                "Could not be re-costed: %s.", ', '.join(failed))
        self.message_post(body=body)

    def _register_hook(self):
        """Fill the profile vendor on orders that predate it, once the
        legacy vendor can exist (see aw.window.template._register_hook).
        The stored compute ran while modules were still loading, when
        there was no vendor to give."""
        super()._register_hook()
        try:
            with self.env.cr.savepoint():
                self.env['aw.window.template']._seed_vendors()
                legacy = self.env['aw.profile.rate']._legacy_vendor()
                orders = self.sudo().search([
                    ('aw_profile_vendor_id', '=', False),
                    ('aw_design_ids', '!=', False)])
                for order in orders:
                    first = order.aw_design_ids.sorted('id')[:1]
                    vendor = first.template_id.default_vendor_id or legacy
                    if vendor:
                        order.aw_profile_vendor_id = vendor
        except Exception:
            _logger.exception("aw_fenestration_design: order vendor fill failed")

    @api.depends('aw_design_ids.template_id.default_vendor_id')
    def _compute_aw_profile_vendor(self):
        for order in self:
            if order.aw_profile_vendor_id:
                continue
            first = order.aw_design_ids.sorted('id')[:1]
            order.aw_profile_vendor_id = (
                first.template_id.default_vendor_id
                or self.env['aw.profile.rate']._legacy_vendor())

    def _confirmation_error_message(self):
        """Core's own pre-confirmation hook (sale.order.action_confirm
        loops over it and raises whatever it returns), so this rides
        along with core's "some lines are missing a product" check
        rather than wrapping action_confirm itself."""
        self.ensure_one()
        error = super()._confirmation_error_message()
        if error:
            return error
        incomplete = self.aw_design_ids._incomplete_dimension_designs()
        if incomplete:
            return _(
                "These windows still need a width and a height before "
                "the order can be confirmed:\n%s",
                '\n'.join('- %s' % d.display_name for d in incomplete))
        # The margin floor is a warning in Checks only; it does not
        # block confirmation.
        return False

    aw_cut_plan_ids = fields.One2many(
        'aw.cut.plan', 'sale_order_id', string='Cutting Plans')

    def _batch_free_designs(self):
        """The windows that are in no active (not cancelled) batch."""
        self.ensure_one()
        taken = self.aw_cut_plan_ids.filtered(
            lambda p: p.state != 'cancel').design_ids
        return self.aw_design_ids - taken

    def action_cutting_plan(self):
        """The quote's cutting batches. With none yet, straight to making
        the first one. Opening a quote never runs the optimiser: a batch is
        solved when it is made, and a stale one waits for Regenerate."""
        self.ensure_one()
        if not self.aw_design_ids:
            raise UserError(_("This quote has no fenestration windows."))
        if not self.aw_cut_plan_ids:
            return self.action_new_batch()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Cutting batches"),
            'res_model': 'aw.cut.plan',
            'view_mode': 'list,form',
            'views': [[False, 'list'], [False, 'form']],
            'domain': [('sale_order_id', '=', self.id)],
        }

    def action_new_batch(self):
        """Tick the windows for a new cutting batch."""
        self.ensure_one()
        free = self._batch_free_designs()
        if not self.aw_design_ids:
            raise UserError(_("This quote has no fenestration windows."))
        if not free:
            raise UserError(_(
                "Every window is already in a batch. Take one out of a "
                "Draft batch, or cancel that batch, to make a new one."))
        # Design Ref order (W2 before W10). Only the order of the rows: the
        # windows offered and the batch made from them are the same.
        wizard = self.env['aw.cut.batch.wizard'].create({
            'order_id': self.id,
            'line_ids': [(0, 0, {'design_id': design.id})
                         for design in free.sorted(
                             key=lambda d: natural_key(d.name, d.id))],
        })
        return {
            'type': 'ir.actions.act_window',
            'name': _("New batch"),
            'res_model': 'aw.cut.batch.wizard',
            'res_id': wizard.id,
            'view_mode': 'form',
            'views': [(self.env.ref(
                'aw_fenestration_design.view_aw_cut_batch_wizard_form'
            ).id, 'form')],
            'target': 'new',
        }

    def _create_fenestration_position(self, series, name=None,
                                      location=None, family=None,
                                      spec=None, lock_system=False):
        """Create the quote line and its design together. The line comes
        first because aw.design.sale_order_line_id is what ties the two
        together. Shared by both entry points -- the direct button when
        the quote has a default Series, and the wizard when it doesn't."""
        self.ensure_one()
        if self.state not in ('draft', 'sent'):
            raise UserError(_(
                "Windows can only be added while the order is still a "
                "quotation."))

        product = self.env.ref(
            'aw_fenestration_design.product_fenestration_position')
        # Counted before the line exists, and by search rather than off
        # self.aw_design_ids, so a stale cache can't hand two positions
        # the same ref.
        position_no = self.env['aw.design'].search_count([
            ('sale_order_id', '=', self.id),
        ]) + 1

        line = self.env['sale.order.line'].create({
            'order_id': self.id,
            'product_id': product.product_variant_id.id,
            'product_uom_qty': 1,
        })
        design = self.env['aw.design'].create({
            'name': name or 'W%s' % position_no,
            'location': location or False,
            'qty': 1,
            'window_series_id': series.id,
            # Falls back to the system's own family so a caller that
            # predates families still produces a consistent design.
            'family_id': (family or series.family_id).id or False,
            # Phase 7e: the quote's own default colour, passed EXPLICITLY
            # rather than through the context. aw.design.finish_id is
            # required with a default of Natural, and a default cannot
            # see the order it is being created against -- so the one
            # place that does hold the order says so here.
            'finish_id': (self.aw_default_finish_id.id
                          or self.env['aw.design']._default_finish()),
            # Both only ever set by the Add Position wizard when a frame
            # type was chosen explicitly. Absent, the design behaves
            # exactly as before: no spec until _resolve_spec fills one,
            # and a system the panels are free to correct.
            'template_id': spec.id if spec else False,
            'system_locked': lock_system,
            'sale_order_line_id': line.id,
        })
        # A design with no rows at all gives the configurator nothing to
        # draw or select, so it opens on an empty frame with no way in.
        # One row, one leaf of the Series' first allowed type is the
        # smallest thing that's actually editable. Sizes stay 0 -- they're
        # filled in on the configurator, and the leaf inherits whatever
        # the design's width/height become.
        leaf_type = series.leaf_type_ids[:1]
        if leaf_type:
            self.env['aw.design.row'].create({
                'design_id': design.id,
                'height_mm': design.height_mm,
                'leaf_ids': [(0, 0, {
                    'width_mm': design.width_mm,
                    'leaf_type_id': leaf_type.id,
                })],
            })
            design._renumber_panels()
        return design

    def action_add_position(self):
        """Straight through when the quote has a default Series, otherwise
        via the wizard -- aw.design.window_series_id is required and the
        design has to exist before its form can open, so the Series has to
        be settled one way or the other up front."""
        self.ensure_one()
        if not self.env['aw.window.family'].search_count([]):
            raise UserError(_(
                "No Glazing Family exists yet. Create at least one under "
                "Fenestration before adding windows to a quote."))

        # The wizard opens even when the quote has a default Series, with
        # that default pre-filled. It used to be skipped entirely, which
        # made a one-off Series a detour: create the position, then go and
        # change it on the design. One dialog, already answered, is
        # cheaper than that.
        context = {'default_order_id': self.id}
        if self.aw_default_family_id:
            context['default_family_id'] = self.aw_default_family_id.id
            # Don't re-offer to set a default that is already set.
            context['default_set_as_default'] = False
        elif self.aw_default_series_id.family_id:
            # A quote from before families still has a default system.
            context['default_family_id'] = \
                self.aw_default_series_id.family_id.id
        return {
            'type': 'ir.actions.act_window',
            'name': _("Add Window"),
            'res_model': 'aw.design.position.wizard',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'view_id': self.env.ref(
                'aw_fenestration_design.view_aw_design_position_wizard_form').id,
            'target': 'new',
            'context': context,
        }


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    aw_design_ids = fields.One2many(
        'aw.design', 'sale_order_line_id', string='Fenestration Design')
    # The window's Design Ref, shown first in the line list. Not stored.
    aw_design_ref = fields.Char(
        string='Ref', compute='_compute_aw_design_ref')

    @api.depends('aw_design_ids.name')
    def _compute_aw_design_ref(self):
        for line in self:
            line.aw_design_ref = line.aw_design_ids[:1].name or False

    def action_open_design(self):
        """The design's History page. The quote tab uses the configurator
        (action_open_configurator)."""
        self.ensure_one()
        return self.aw_design_ids[:1].action_open_design()

    def action_open_configurator(self):
        self.ensure_one()
        return self.aw_design_ids[:1].action_open_configurator()
