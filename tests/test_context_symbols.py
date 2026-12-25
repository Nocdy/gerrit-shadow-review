import unittest

from shadow_review import java_symbols as j
from shadow_review import data_symbols as d


class TestJavaSymbols(unittest.TestCase):

    def test_cross_package_import_and_private_field_call(self):
        """1. Cross-package import: class with private Port port field,
        method calls port.fetch(id). Node refs contain call:foo.Port.fetch
        and do NOT contain call:<own-class>.fetch."""
        text = (
            "package demo;\n"
            "import foo.Port;\n"
            "class Service {\n"
            "  private Port port;\n"
            "  void run() {\n"
            "    port.fetch(id);\n"
            "  }\n"
            "}\n"
        )
        nodes = j.scan("Service.java", text)
        self.assertIsInstance(nodes, list)
        self.assertGreater(len(nodes), 0)

        # Collect all refs and defs across every node
        all_refs = []
        all_defs = []
        for node in nodes:
            self.assertIn("symbol", node)
            self.assertIsInstance(node["symbol"], str)
            self.assertIn("start", node)
            self.assertIsInstance(node["start"], int)
            self.assertIn("end", node)
            self.assertIsInstance(node["end"], int)
            self.assertIn("defs", node)
            self.assertIsInstance(node["defs"], list)
            self.assertIn("refs", node)
            self.assertIsInstance(node["refs"], list)
            self.assertIn("uncertain", node)
            self.assertIsInstance(node["uncertain"], bool)
            all_refs.extend(node["refs"])
            all_defs.extend(node["defs"])

        # The method node should reference call:foo.Port.fetch
        self.assertIn("call:foo.Port.fetch", all_refs)

        # Should NOT reference call:Service.fetch (own class)
        own_class_refs = [r for r in all_refs if r.startswith("call:Service.")]
        self.assertEqual(len(own_class_refs), 0)

        # The type should be defined
        self.assertIn("type:demo.Service", all_defs)

    def test_public_interface_method_signature(self):
        """2. Public interface method signature generates decl:demo.Mapper.find,
        refs contain call:demo.Mapper.find."""
        text = (
            "package demo;\n"
            "public interface Mapper {\n"
            "  List find(String id);\n"
            "}\n"
        )
        nodes = j.scan("Mapper.java", text)
        self.assertIsInstance(nodes, list)
        self.assertGreater(len(nodes), 0)

        all_refs = []
        all_defs = []
        for node in nodes:
            all_refs.extend(node["refs"])
            all_defs.extend(node["defs"])

        # decl:demo.Mapper.find should appear in defs
        self.assertIn("decl:demo.Mapper.find", all_defs)

        # call:demo.Mapper.find should appear in refs
        self.assertIn("call:demo.Mapper.find", all_refs)

    def test_spring_xml_bean_id_class_property_ref(self):
        """3. Spring XML with multi-line bean id, class, and property ref."""
        text = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            "<beans>\n"
            "  <bean\n"
            '    id="myService"\n'
            '    class="com.example.Service">\n'
            "    <property\n"
            '      name="port"\n'
            '      ref="myPort"/>\n'
            "  </bean>\n"
            "</beans>\n"
        )
        nodes = d.scan("applicationContext.xml", text)
        self.assertIsInstance(nodes, list)
        self.assertGreater(len(nodes), 0)

        all_refs = []
        all_defs = []
        for node in nodes:
            all_refs.extend(node["refs"])
            all_defs.extend(node["defs"])

        # bean:myService should be defined
        self.assertIn("bean:myService", all_defs)

        # The property ref="myPort" should produce a ref to bean:myPort
        self.assertIn("bean:myPort", all_refs)

    def test_mybatis_xml_include_refid_resultmap_dynamic_table(self):
        """4. MyBatis XML with valid public DOCTYPE (no network fetch),
        same-namespace include refid, resultMap, FROM ledger.entry,
        ${table} dynamic uncertainty."""
        text = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!DOCTYPE mapper PUBLIC '
            '"-//mybatis.org//DTD Mapper 3.0//EN" '
            '"http://mybatis.org/dtd/mybatis-3-mapper.dtd">\n'
            '<mapper namespace="demo.LedgerMapper">\n'
            '  <sql id="baseCols">id, name</sql>\n'
            '  <select id="find" resultMap="ledgerMap">\n'
            "    SELECT <include refid=\"baseCols\"/>\n"
            "    FROM ledger.entry\n"
            "    WHERE tbl = ${table}\n"
            "  </select>\n"
            '  <resultMap id="ledgerMap" type="demo.Ledger">\n'
            '    <id property="id" column="id"/>\n'
            "  </resultMap>\n"
            "</mapper>\n"
        )
        nodes = d.scan("LedgerMapper.xml", text)
        self.assertIsInstance(nodes, list)
        self.assertGreater(len(nodes), 0)

        all_refs = []
        all_defs = []
        uncertain_nodes = []
        for node in nodes:
            all_refs.extend(node["refs"])
            all_defs.extend(node["defs"])
            if node["uncertain"]:
                uncertain_nodes.append(node)

        # sql:ledger.entry should be referenced (FROM ledger.entry)
        self.assertIn("sql:ledger.entry", all_refs)

        # ${table} is dynamic — at least one node should be uncertain
        self.assertGreater(len(uncertain_nodes), 0)

        # include refid="baseCols" should produce a ref with full namespace
        self.assertIn("call:demo.LedgerMapper.baseCols", all_refs)

        # resultMap="ledgerMap" should produce a ref with full namespace
        self.assertIn("call:demo.LedgerMapper.ledgerMap", all_refs)

    def test_spring_xml_resource_path_matching(self):
        """Spring XML bean property value classpath:db/install.sql matches
        the correct SQL file but not an archive variant."""
        xml_text = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<beans>\n'
            '  <bean id="dao">\n'
            '    <property name="file" value="classpath:db/install.sql"/>\n'
            '  </bean>\n'
            '</beans>\n'
        )
        sql_correct = (
            'CREATE TABLE target (\n'
            '  id INT\n'
            ');\n'
        )
        sql_archive = (
            'CREATE TABLE target (\n'
            '  id INT\n'
            ');\n'
        )
        xml_nodes = d.scan("beans.xml", xml_text)
        correct_nodes = d.scan("src/main/resources/db/install.sql", sql_correct)
        archive_nodes = d.scan("src/main/resources/archive/install.sql", sql_archive)

        xml_refs = []
        for node in xml_nodes:
            xml_refs.extend(node["refs"])
        self.assertIn("resource:db/install.sql", xml_refs)

        correct_defs = []
        for node in correct_nodes:
            correct_defs.extend(node["defs"])
        self.assertIn("resource:db/install.sql", correct_defs)

        archive_defs = []
        for node in archive_nodes:
            archive_defs.extend(node["defs"])
        self.assertNotIn("resource:db/install.sql", archive_defs)

    def test_mybatis_xml_multiline_from_table_ref(self):
        """MyBatis XML select with FROM and schema.orders separated by
        newline still produces sql:schema.orders in refs."""
        text = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!DOCTYPE mapper PUBLIC '
            '"-//mybatis.org//DTD Mapper 3.0//EN" '
            '"http://mybatis.org/dtd/mybatis-3-mapper.dtd">\n'
            '<mapper namespace="demo.Dao">\n'
            '  <select id="query">\n'
            "    SELECT *\n"
            "    FROM\n"
            "    schema.orders\n"
            "  </select>\n"
            '</mapper>\n'
        )
        nodes = d.scan("DaoMapper.xml", text)
        all_refs = []
        for node in nodes:
            all_refs.extend(node["refs"])
        self.assertIn("sql:schema.orders", all_refs)

    def test_xml_custom_entity_rejected(self):
        """5. XML with custom entity definition should raise ValueError."""
        text = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!DOCTYPE beans [\n'
            '  <!ENTITY myEntity "some value">\n'
            ']>\n'
            "<beans>\n"
            '  <bean id="x" class="Y"/>\n'
            "</beans>\n"
        )
        with self.assertRaises(ValueError):
            d.scan("custom_entity.xml", text)

    def test_sql_create_table_and_select_reference(self):
        """6. SQL multi-line CREATE TABLE orders (...) and
        SELECT * FROM orders; — refs and defs contain sql:orders
        and resource:schema.sql."""
        text = (
            "CREATE TABLE orders (\n"
            "  id INT PRIMARY KEY,\n"
            "  name VARCHAR(255)\n"
            ");\n"
            "SELECT * FROM orders;\n"
        )
        nodes = d.scan("schema.sql", text)
        self.assertIsInstance(nodes, list)
        self.assertGreater(len(nodes), 0)

        all_refs = []
        all_defs = []
        for node in nodes:
            all_refs.extend(node["refs"])
            all_defs.extend(node["defs"])

        # sql:orders should be defined (CREATE TABLE)
        self.assertIn("sql:orders", all_defs)

        # sql:orders should be referenced (SELECT FROM orders)
        self.assertIn("sql:orders", all_refs)

        # resource:schema.sql should appear in defs
        self.assertIn("resource:schema.sql", all_defs)


if __name__ == "__main__":
    unittest.main()
