Ícones: Material Symbols Outlined (Google), licença Apache 2.0 (LICENSE-material-symbols.txt).

`../icons.js` guarda só o `d` dos paths. Para acrescentar um ícone `nome`:

    curl -o nome.svg https://fonts.gstatic.com/s/i/short-term/release/materialsymbolsoutlined/nome/default/24px.svg

e copie o atributo `d` do `<path>` para `ICON_PATHS` em `icons.js`.
