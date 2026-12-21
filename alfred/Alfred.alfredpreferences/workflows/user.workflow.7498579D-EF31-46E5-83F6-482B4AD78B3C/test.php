<?php
require('workflows.php');
$w = new Workflows();
$cache = $w->cache().'/file.txt';
var_dump($cache);
if(!file_exists($cache)){
	file_put_contents($cache, '');
}
$w->write('Lorem Ipsum Dolor Sit Amet', $cache);
echo var_export($w);
?>