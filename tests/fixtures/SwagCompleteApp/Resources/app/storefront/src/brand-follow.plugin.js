const { PluginBaseClass } = window;

export default class BrandFollow extends PluginBaseClass {
    init() {
        this.el.addEventListener('click', () => this.el.classList.toggle('is-followed'));
    }
}
