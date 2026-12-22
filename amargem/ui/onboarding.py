"""Apresentação da primeira execução: curta, opcional e mostrada uma única vez."""

from typing import TYPE_CHECKING

from gi.repository import Adw, Gtk

from .. import APP_ID, APP_NAME, autostart, entrelinhas
from ..i18n import _
from ..models import STYLE_LABELS, STYLES, Note
from .appearance import Choice
from .integration import ExtensionRow
from .looks import apply_look
from .pickers import ColorPicker

if TYPE_CHECKING:
    from .main_window import MainWindow


class OnboardingDialog(Adw.Dialog):
    def __init__(self, central: "MainWindow"):
        super().__init__(title=APP_NAME, content_width=520, content_height=540)
        self.central = central
        self.config = central.config
        self._found = entrelinhas.detect()
        self._pages = [self._intro(), self._look(), self._desktop(), self._startup(),
                       self._companion()]
        self._position = 0
        self._stack = Gtk.Stack(
            vexpand=True, transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT,
            transition_duration=180 if self.config["animations"] else 0,
        )
        for index, page in enumerate(self._pages):
            self._stack.add_named(page, str(index))
        self._back = Gtk.Button(label=_("Voltar"), css_classes=["flat"])
        self._back.connect("clicked", lambda _button: self._go(-1))
        self._next = Gtk.Button(css_classes=["suggested-action"])
        self._next.connect("clicked", lambda _button: self._go(1))
        self._dots = Gtk.Label(css_classes=["dim-label", "caption"])
        actions = Gtk.CenterBox(margin_start=18, margin_end=18, margin_top=6, margin_bottom=18)
        actions.set_start_widget(self._back)
        actions.set_center_widget(self._dots)
        actions.set_end_widget(self._next)
        skip = Gtk.Button(label=_("Pular"), css_classes=["flat"])
        skip.connect("clicked", lambda _button: self.close())
        header = Adw.HeaderBar(show_title=False, show_end_title_buttons=False,
                               show_start_title_buttons=False)
        header.pack_end(skip)
        self._skip = skip
        view = Adw.ToolbarView(content=self._stack)
        view.add_top_bar(header)
        view.add_bottom_bar(actions)
        self.set_child(view)
        self.set_default_widget(self._next)
        # Fechar de qualquer maneira conta como visto: a apresentação não volta sozinha.
        self.connect("closed", lambda _dialog: self.config.update(
            {"onboarding_done": True, "entrelinhas_suggested": True}))
        self._go(0)

    def _go(self, step: int) -> None:
        if self._position + step >= len(self._pages):
            self.close()
            return
        self._position = max(0, self._position + step)
        last = self._position == len(self._pages) - 1
        self._stack.set_visible_child_name(str(self._position))
        self._back.set_opacity(1 if self._position else 0)
        self._back.set_sensitive(self._position > 0)
        self._dots.set_label(f"{self._position + 1} / {len(self._pages)}")
        self._skip.set_visible(not last)
        labels = {0: _("Começar")}
        self._next.set_label(labels.get(self._position, _("Continuar")))
        if last:
            self._next.set_label(_("Concluir") if self._found else _("Agora não"))

    @staticmethod
    def _page(title: str, text: str, *widgets: Gtk.Widget) -> Gtk.Box:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, valign=Gtk.Align.CENTER,
                       margin_start=42, margin_end=42)
        page.append(Gtk.Label(label=title, css_classes=["serif-title", "title-1"], wrap=True,
                              justify=Gtk.Justification.CENTER))
        page.append(Gtk.Label(label=text, wrap=True, justify=Gtk.Justification.CENTER,
                              css_classes=["body"], max_width_chars=46))
        for widget in widgets:
            page.append(widget)
        return page

    def _intro(self) -> Gtk.Box:
        page = self._page(
            APP_NAME,
            _("Pequenas anotações para grandes ideias.\n\nEscreva uma nota, deixe-a sobre a área "
              "de trabalho e volte a ela quando precisar. Tudo é salvo sozinho, só neste "
              "computador."),
        )
        page.prepend(Gtk.Image(icon_name=APP_ID, pixel_size=112))
        return page

    def _look(self) -> Gtk.Box:
        self._sample = Gtk.Label(
            label=_("Uma ideia para depois"), css_classes=["note-card"], width_request=230,
            height_request=110, halign=Gtk.Align.CENTER, yalign=0, xalign=0,
        )
        theme = Choice(
            [("system", {"label": _("Sistema")}), ("light", {"label": _("Claro")}),
             ("dark", {"label": _("Escuro")})],
            lambda value: self.config.update({"theme": value}),
        )
        theme.select(self.config["theme"])
        style = Choice([(name, {"label": STYLE_LABELS[name]}) for name in STYLES],
                       lambda value: self._choose(default_style=value))
        style.select(self.config["default_style"])
        self._colors = ColorPicker(lambda color: self._choose(default_color=color))
        page = self._page(
            _("Do seu jeito"), _("Escolha o ponto de partida. Cada nota pode ter outra aparência."),
            self._sample, self._colors, style, theme,
        )
        self._choose()
        return page

    def _choose(self, **changes: str) -> None:
        self.config.update(changes)
        self._colors.select(self.config["default_color"])
        apply_look(self._sample, Note(color=self.config["default_color"],
                                      style=self.config["default_style"]), card=True)

    def _desktop(self) -> Gtk.Box:
        group = Adw.PreferencesGroup()
        group.add(ExtensionRow(self.central.app))
        return self._page(
            _("Sobre o papel de parede"),
            _("Uma pequena extensão do GNOME mantém as notas na área de trabalho, abaixo das "
              "janelas. Sem ela, as notas abrem em janelas comuns."), group,
        )

    def _startup(self) -> Gtk.Box:
        row = Adw.SwitchRow(title=_("Iniciar com o sistema"), active=autostart.is_enabled())
        row.connect("notify::active", lambda row, _p: autostart.set_enabled(row.get_active()))
        group = Adw.PreferencesGroup()
        group.add(row)
        return self._page(
            _("Sempre por perto"),
            _("Ao entrar na sessão, suas notas voltam ao lugar e os lembretes chegam na hora."),
            group,
        )

    def _companion(self) -> Gtk.Box:
        if self._found:
            return self._page(
                _("Junto do Entrelinhas"),
                _("Quando uma nota pedir mais espaço, escolha “Continuar no Entrelinhas” no menu "
                  "dela. O documento e a nota continuam vinculados."),
            )
        visit = Gtk.Button(label=_("Conhecer o Entrelinhas"), halign=Gtk.Align.CENTER,
                           css_classes=["pill"])
        visit.connect("clicked", lambda _button: Gtk.UriLauncher.new(entrelinhas.WEBSITE).launch(
            self.central, None, None))
        return self._page(
            _("Conheça também o Entrelinhas"),
            _("Algumas ideias precisam de um pouco mais de espaço.\n\nContinue suas anotações no "
              "Entrelinhas, um editor de textos feito para acompanhar seus pensamentos."), visit,
        )
