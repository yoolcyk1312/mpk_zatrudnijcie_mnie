-- Wzorzec wykonywany przez narzędzie instalacji po uzupełnieniu odbiorcy.
CREATE DATABASE LINK mpk_b CONNECT TO mpk_link_reader
IDENTIFIED BY "{reader_password}" USING '{descriptor}';
