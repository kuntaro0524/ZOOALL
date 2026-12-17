import sys
import os
import MyDate
import ESA

# Root directory from CSV file
root_dir = os.getcwd()
esa_csv = sys.argv[1]

# zoo.db file check and remake and save
d = MyDate.MyDate()
time_str = d.getNowMyFormat(option="sec")
dbfile = "%s/zoo_%s.db" % (root_dir, time_str)
esa = ESA.ESA(dbfile)
esa.makeTable(esa_csv)
