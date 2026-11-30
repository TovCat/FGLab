"""Studio Rail: semantic groups in three fixed columns, independent of height."""
import math

def rail_groups(groups):
    result=[];top=10
    for n in groups:
        rows=math.ceil(n/3);height=18+rows*36+(rows-1)*4
        result.append((top,height,[(i%3*47,18+i//3*40) for i in range(n)]));top+=height+13
    return result

def positions(groups,height=None,cell_height=None):
    # Retained API for callers; capacity never rearranges semantic groups.
    return [(top+y,x/47) for top,_,coords in rail_groups(groups) for x,y in coords],3
