# -*- coding: utf-8 -*-
"""The quote's lines follow the windows' Design Ref (W1, W2, W10; D8 before W1)."""
from odoo.addons.aw_fenestration_design.tests.common import (
    seeded_family_series)
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestDesignRefOrder(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.family, cls.series = seeded_family_series(env)
        cls.partner = env['res.partner'].create({'name': 'Ref order customer'})

    def _order(self):
        return self.env['sale.order'].create({
            'partner_id': self.partner.id,
            'aw_default_series_id': self.series.id})

    def _add(self, order, name):
        return order._create_fenestration_position(
            self.series, name=name, family=self.family)

    def _refs(self, order):
        """Design refs in the order the lines read (None for a line with no window)."""
        lines = order.order_line.sorted(lambda l: (l.sequence, l.id))
        return [l.aw_design_ids[:1].name or None for l in lines]

    def _sequences(self, order):
        return {l.id: l.sequence for l in order.order_line}

    def test_lines_follow_the_ref_as_windows_are_added(self):
        order = self._order()
        for name in ('W10', 'W2', 'W1', 'D8'):
            self._add(order, name)
        self.assertEqual(self._refs(order), ['D8', 'W1', 'W2', 'W10'])

    def test_a_line_with_no_window_goes_last(self):
        order = self._order()
        self.env['sale.order.line'].create({
            'order_id': order.id, 'name': 'Delivery', 'sequence': 1})
        self._add(order, 'W2')
        self._add(order, 'W1')
        self.assertEqual(self._refs(order), ['W1', 'W2', None])

    def _note(self, order, text, kind, after):
        """A section or note line placed directly under `after`."""
        return self.env['sale.order.line'].create({
            'order_id': order.id, 'name': text, 'display_type': kind,
            'sequence': after.sequence + 1})

    def _names(self, order):
        lines = order.order_line.sorted(lambda l: (l.sequence, l.id))
        return [l.aw_design_ids[:1].name or l.name for l in lines]

    def test_a_note_stays_under_its_window_and_a_heading_stays_on_top(self):
        order = self._order()
        w1 = self._add(order, 'W1')
        w2 = self._add(order, 'W2')
        heading = self.env['sale.order.line'].create({
            'order_id': order.id, 'name': 'Ground floor',
            'display_type': 'line_section', 'sequence': 0})
        self._note(order, 'Note for W2', 'line_note', w2.sale_order_line_id)
        self._note(order, 'Second note', 'line_note', w2.sale_order_line_id)
        # W2 moves above W1 once W1 is renamed W3
        w1.name = 'W3'
        self.assertEqual(
            self._names(order),
            ['Ground floor', 'W2', 'Note for W2', 'Second note', 'W3'])
        self.assertEqual(heading.sequence, min(order.order_line.mapped('sequence')))

    def test_a_plain_line_goes_last_with_its_own_note(self):
        order = self._order()
        plain = self.env['sale.order.line'].create({
            'order_id': order.id, 'name': 'Delivery', 'sequence': 1})
        self._note(order, 'Delivery note', 'line_note', plain)
        self._add(order, 'W2')
        self._add(order, 'W1')
        self.assertEqual(self._names(order),
                         ['W1', 'W2', 'Delivery', 'Delivery note'])

    def test_the_line_shows_its_ref(self):
        order = self._order()
        design = self._add(order, 'W7')
        self.assertEqual(design.sale_order_line_id.aw_design_ref, 'W7')
        design.name = 'W8'
        self.assertEqual(design.sale_order_line_id.aw_design_ref, 'W8')

    def test_changing_a_ref_moves_the_line(self):
        order = self._order()
        first = self._add(order, 'W1')
        self._add(order, 'W2')
        self._add(order, 'W3')
        first.name = 'W9'
        self.assertEqual(self._refs(order), ['W2', 'W3', 'W9'])

    def test_a_plain_save_leaves_a_dragged_line_where_it_is(self):
        order = self._order()
        w1 = self._add(order, 'W1')
        self._add(order, 'W2')
        # the user drags W1 to the bottom
        w1.sale_order_line_id.sequence = 999
        # a configurator save writes the header back, name unchanged
        w1.write({'name': 'W1', 'location': 'Kitchen'})
        self.assertEqual(self._refs(order), ['W2', 'W1'])
        # the button puts it right
        order.action_sort_by_ref()
        self.assertEqual(self._refs(order), ['W1', 'W2'])

    def test_a_confirmed_order_keeps_its_sequences(self):
        order = self._order()
        w1 = self._add(order, 'W1')
        self._add(order, 'W2')
        w1.sale_order_line_id.sequence = 999
        before = self._sequences(order)
        order.state = 'sale'
        order.action_sort_by_ref()
        w1.name = 'W5'
        self.assertEqual(self._sequences(order), before)
        self.assertEqual(self._refs(order), ['W2', 'W5'])

    def test_a_sent_quotation_is_sorted(self):
        order = self._order()
        self._add(order, 'W3')
        order.state = 'sent'
        self._add(order, 'W1')
        self.assertEqual(self._refs(order), ['W1', 'W3'])

    def test_the_fenestration_tab_is_in_ref_order(self):
        order = self._order()
        for name in ('W10', 'W2', 'D8', 'W1'):
            self._add(order, name)
        self.assertEqual(
            order.aw_design_sorted_ids.mapped('name'), ['D8', 'W1', 'W2', 'W10'])
        self.assertEqual(
            sorted(order.aw_design_sorted_ids.ids), sorted(order.aw_design_ids.ids))

    def test_make_copies_leaves_the_lines_in_order(self):
        order = self._order()
        design = self._add(order, 'W1')
        self._add(order, 'W2')
        wizard = self.env['aw.design.copies.wizard'].create({
            'design_id': design.id, 'locations': 'Hall\nStudy'})
        wizard.action_make()
        refs = self._refs(order)
        self.assertEqual(refs, sorted(refs, key=lambda r: int(r[1:])))
        self.assertEqual(len(refs), 4)
